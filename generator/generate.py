#!/usr/bin/env python3
"""Shared Lane data generator (placeholder).

Writes the register's raw tables as parquet files to data/raw/pos/.

- Public parameters come from config/generator.yaml.
- Hidden parameters come from private/truth.yaml if it exists, otherwise from
  config/truth.example.yaml. The script prints which file it used.
- Deterministic: every random draw comes from a named stream seeded from
  `seed` in the config, so extending one behavior does not shift the random
  draws of the others.

Run from anywhere:  python generator/generate.py
"""

from __future__ import annotations

import calendar
import hashlib
import math
import random
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import yaml

from ledger import write_ledger

REPO = Path(__file__).resolve().parents[1]
CONFIG_PATH = REPO / "config" / "generator.yaml"
PRIVATE_TRUTH_PATH = REPO / "private" / "truth.yaml"
EXAMPLE_TRUTH_PATH = REPO / "config" / "truth.example.yaml"
# Hidden multipliers, each scaling one public rate in config/generator.yaml.
HIDDEN_KEYS = {f"h{i:02d}" for i in range(1, 16)}
POS_DIR = REPO / "data" / "raw" / "pos"

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
COUNTERS = ["cafe", "shop"]

# Synthetic name parts. Combinations are random and refer to no one.
FIRST_NAMES = [
    "Alex", "Bea", "Carmen", "Dev", "Elena", "Femi", "Gus", "Hana", "Ivan",
    "Jo", "Kai", "Lena", "Marco", "Nadia", "Omar", "Priya", "Quinn", "Rosa",
    "Sam", "Tomas", "Uma", "Vic", "Wren", "Yusuf", "Zoe",
]
LAST_NAMES = [
    "Abbott", "Barros", "Chen", "Dalton", "Eze", "Fischer", "Garza", "Hale",
    "Ito", "Jensen", "Kowalski", "Lindqvist", "Mendez", "Novak", "Okafor",
    "Patel", "Quist", "Reyes", "Sato", "Turner", "Ulrich", "Varga", "Walsh",
    "Young", "Zeller",
]


# --------------------------------------------------------------------------
# Output schemas. Money is DECIMAL(10,2); timestamps are local store time.
# --------------------------------------------------------------------------

MONEY = "DECIMAL(10,2)"

SCHEMAS: dict[str, dict[str, str]] = {
    "customers": {
        "customer_id": "VARCHAR",
        "first_name": "VARCHAR",
        "last_name": "VARCHAR",
        "created_at": "TIMESTAMP",
    },
    "bikes": {
        "bike_id": "VARCHAR",
        "customer_id": "VARCHAR",
        "bike_type": "VARCHAR",
        "model_year": "INTEGER",
        "added_at": "TIMESTAMP",
    },
    "card_tokens": {
        "card_token": "VARCHAR",
        "customer_id": "VARCHAR",
        "linked_at": "TIMESTAMP",
    },
    "pos_tickets": {
        "ticket_id": "VARCHAR",
        "created_at": "TIMESTAMP",
        "staff_id": "VARCHAR",
        "customer_id": "VARCHAR",
        "ticket_type": "VARCHAR",
        "refund_of_ticket_id": "VARCHAR",
        "payment_method": "VARCHAR",
        "card_token": "VARCHAR",
        "gift_card_id": "VARCHAR",
        "subtotal": MONEY,
        "tax": MONEY,
        "total": MONEY,
    },
    "pos_ticket_lines": {
        "ticket_line_id": "VARCHAR",
        "ticket_id": "VARCHAR",
        "line_number": "INTEGER",
        "sku": "VARCHAR",
        "item_name": "VARCHAR",
        "register_category": "VARCHAR",
        "business": "VARCHAR",
        "quantity": "INTEGER",
        "unit_price": MONEY,
        "line_amount": MONEY,
        "taxable": "BOOLEAN",
        "tax_amount": MONEY,
        "work_order_id": "VARCHAR",
        "service_plan_id": "VARCHAR",
        "gift_card_id": "VARCHAR",
    },
    "work_orders": {
        "work_order_id": "VARCHAR",
        "customer_id": "VARCHAR",
        "bike_id": "VARCHAR",
        "service_type": "VARCHAR",
        "dropped_off_at": "TIMESTAMP",
        "completed_at": "TIMESTAMP",
        "picked_up_at": "TIMESTAMP",
        "labor_hours": "DECIMAL(5,2)",
        "mechanic_staff_id": "VARCHAR",
        "pickup_ticket_id": "VARCHAR",
    },
    "service_plans": {
        "service_plan_id": "VARCHAR",
        "customer_id": "VARCHAR",
        "bike_id": "VARCHAR",
        "purchase_ticket_line_id": "VARCHAR",
        "purchased_at": "TIMESTAMP",
        "starts_on": "DATE",
        "ends_on": "DATE",
        "price": MONEY,
    },
    "staff_shifts": {
        "shift_id": "VARCHAR",
        "staff_id": "VARCHAR",
        "role": "VARCHAR",
        "counter": "VARCHAR",
        "shift_start": "TIMESTAMP",
        "shift_end": "TIMESTAMP",
        "hourly_rate": MONEY,
    },
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def to_cents(value) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_UP))


def to_money(cents: int | None) -> Decimal | None:
    return None if cents is None else Decimal(cents).scaleb(-2)


def tax_cents(amount: int, taxable: bool, rate: Decimal) -> int:
    """Sales tax on one line, rounded half up. Refund lines get negative tax."""
    if not taxable:
        return 0
    tax = int((Decimal(abs(amount)) * rate).to_integral_value(ROUND_HALF_UP))
    return tax if amount >= 0 else -tax


def weighted_choice(rng: random.Random, weights: dict):
    keys = list(weights)
    return rng.choices(keys, [weights[k] for k in keys])[0]


def poisson(rng: random.Random, lam: float) -> int:
    """Poisson draw (Knuth's method; fine for the small daily rates used here)."""
    if lam <= 0:
        return 0
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    year, month = d.year + m // 12, m % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


# --------------------------------------------------------------------------
# Context: config, hidden parameters, calendar
# --------------------------------------------------------------------------

@dataclass
class Context:
    cfg: dict
    truth: dict

    @property
    def seed(self) -> int:
        return self.cfg["seed"]

    @property
    def start(self) -> date:
        return self.cfg["dates"]["start"]

    @property
    def end(self) -> date:
        return self.cfg["dates"]["end"]

    @property
    def end_of_range(self) -> datetime:
        return datetime.combine(self.end, time(23, 59, 59))

    @property
    def tax_rate(self) -> Decimal:
        return Decimal(str(self.cfg["sales_tax_rate"]))

    def hidden(self, key: str) -> float:
        """A hidden multiplier from the truth file. 1.0 leaves the public rate unchanged."""
        return float(self.truth["hidden"][key])

    def rng(self, stream: str) -> random.Random:
        """An independent, reproducible random stream for one behavior."""
        return random.Random(f"{self.seed}:{stream}")

    def days(self):
        d = self.start
        while d <= self.end:
            yield d
            d += timedelta(days=1)

    def hours(self, counter: str, d: date):
        return self.cfg["hours"][counter].get(WEEKDAYS[d.weekday()])

    def is_open(self, counter: str, d: date) -> bool:
        return self.hours(counter, d) is not None

    def is_open_at(self, counter: str, ts: datetime) -> bool:
        hours = self.hours(counter, ts.date())
        return hours is not None and hours[0] <= ts.hour < hours[1]

    def next_open_day(self, counter: str, d: date) -> date:
        while not self.is_open(counter, d):
            d += timedelta(days=1)
        return d

    def daily_rate(self, volume_key: str, season: str | None, d: date) -> float:
        rate = self.cfg["volume"][volume_key]
        if season:
            s = self.cfg["seasonality"]
            rate *= s["month"][season][d.month] * s["weekday"][season][WEEKDAYS[d.weekday()]]
        return rate


def random_time(rng: random.Random, ctx: Context, counter: str, d: date) -> datetime:
    """A timestamp within the counter's opening hours, weighted by hour of day."""
    open_h, close_h = ctx.hours(counter, d)
    profile = ctx.cfg["seasonality"]["hour"][counter]
    hours = list(range(open_h, close_h))
    hour = rng.choices(hours, [profile.get(h, 1.0) for h in hours])[0]
    return datetime.combine(d, time(hour, rng.randrange(60), rng.randrange(60)))


def load_inputs() -> Context:
    cfg = yaml.safe_load(CONFIG_PATH.read_text())
    truth_path = PRIVATE_TRUTH_PATH if PRIVATE_TRUTH_PATH.exists() else EXAMPLE_TRUTH_PATH
    print(f"Hidden parameters: {truth_path.relative_to(REPO)}")
    truth = yaml.safe_load(truth_path.read_text())
    keys = set((truth or {}).get("hidden") or {})
    if keys != HIDDEN_KEYS:
        sys.exit(f"{truth_path.relative_to(REPO)}: hidden keys must be exactly {', '.join(sorted(HIDDEN_KEYS))}; "
                 f"missing {sorted(HIDDEN_KEYS - keys)}, unexpected {sorted(keys - HIDDEN_KEYS)}")
    return Context(cfg, truth)


# --------------------------------------------------------------------------
# People: shop accounts, bikes, café regulars, walk-ins, cards
# --------------------------------------------------------------------------

@dataclass
class Person:
    cards: list[str]
    cafe_weight: float = 1.0
    customer: dict | None = None      # shop account, if any


class CardRegistry:
    """Hashed card identifiers as the register sees them."""

    def __init__(self, seed: int):
        self.seed = seed
        self.rows: list[dict] = []

    def new(self, customer_id: str | None = None, linked_at: datetime | None = None) -> str:
        n = len(self.rows) + 1
        token = hashlib.sha256(f"{self.seed}:card:{n}".encode()).hexdigest()[:20]
        self.rows.append({"card_token": token, "customer_id": customer_id, "linked_at": linked_at})
        return token


def build_customers(ctx: Context) -> list[dict]:
    rng = ctx.rng("customers")
    pop = ctx.cfg["population"]
    first_day = pop["account_history_start"]
    span = (ctx.end - first_day).days
    customers = []
    for _ in range(pop["customer_accounts"]):
        d = first_day + timedelta(days=rng.randrange(span + 1))
        created = datetime.combine(d, time(rng.randrange(10, 18), rng.randrange(60), rng.randrange(60)))
        customers.append({
            "first_name": rng.choice(FIRST_NAMES),
            "last_name": rng.choice(LAST_NAMES),
            "created_at": created,
        })
    customers.sort(key=lambda c: c["created_at"])
    for i, c in enumerate(customers, 1):
        c["customer_id"] = f"C{i:04d}"
    return customers


def build_bikes(ctx: Context, customers: list[dict]) -> list[dict]:
    rng = ctx.rng("bikes")
    pop = ctx.cfg["population"]
    lo_year, hi_year = pop["model_years"]
    bikes = []
    for c in customers:
        for k in range(rng.choice(pop["bikes_per_customer"])):
            added = c["created_at"] if k == 0 else c["created_at"] + timedelta(days=rng.randrange(30, 900))
            if added > ctx.end_of_range:
                continue
            bikes.append({
                "customer_id": c["customer_id"],
                "bike_type": weighted_choice(rng, pop["bike_types"]),
                "model_year": min(rng.randint(lo_year, hi_year), added.year + 1),
                "added_at": added,
            })
    bikes.sort(key=lambda b: (b["added_at"], b["customer_id"]))
    for i, b in enumerate(bikes, 1):
        b["bike_id"] = f"B{i:04d}"
    return bikes


def build_people(ctx: Context, customers: list[dict], cards: CardRegistry) -> list[Person]:
    """Account holders (some cards saved to the account) and anonymous café regulars."""
    rng = ctx.rng("people")
    pop = ctx.cfg["population"]
    people = []
    for c in customers:
        tokens = []
        for _ in range(rng.choice(pop["cards_per_person"])):
            linked = None
            if rng.random() < pop["account_card_on_file"] * ctx.hidden("h12"):
                linked = c["created_at"] + timedelta(days=rng.randrange(45), minutes=rng.randrange(1, 600))
                if linked > ctx.end_of_range:
                    linked = None
            tokens.append(cards.new(c["customer_id"] if linked else None, linked))
        weight = pop["account_holder_cafe_weight"] * ctx.hidden("h04") * rng.lognormvariate(0, 1)
        people.append(Person(tokens, weight, customer=c))
    for _ in range(pop["anonymous_regulars"]):
        tokens = [cards.new() for _ in range(rng.choice(pop["cards_per_person"]))]
        people.append(Person(tokens, rng.lognormvariate(0, 1)))
    return people


def new_walk_in(ctx: Context, rng: random.Random, cards: CardRegistry) -> Person:
    """A one-time customer with no account."""
    return Person([cards.new() for _ in range(rng.choice(ctx.cfg["population"]["cards_per_person"]))])


def accounts_with_bikes(people: list[Person], bikes_by_customer: dict, ts: datetime) -> list[Person]:
    return [
        p for p in people
        if p.customer and p.customer["created_at"] <= ts
        and eligible_bikes(bikes_by_customer, p.customer["customer_id"], ts)
    ]


def eligible_bikes(bikes_by_customer: dict, customer_id: str, ts: datetime) -> list[dict]:
    return [b for b in bikes_by_customer.get(customer_id, []) if b["added_at"] <= ts]


# --------------------------------------------------------------------------
# Staff shifts
# --------------------------------------------------------------------------

def shift_window(d: date, open_h: int, close_h: int, slot: int, max_hours: int, buffer: timedelta):
    """Opener, closer, then mid shifts; a short day is one full-day shift each."""
    open_dt = datetime.combine(d, time(open_h)) - buffer
    close_dt = datetime.combine(d, time(close_h)) + buffer
    length = timedelta(hours=max_hours)
    if close_h - open_h <= max_hours:
        return open_dt, close_dt
    if slot == 0:
        return open_dt, open_dt + length
    if slot == 1:
        return close_dt - length, close_dt
    mid_start = open_dt + (close_dt - open_dt - length) / 2
    return mid_start, mid_start + length


def build_shifts(ctx: Context) -> list[dict]:
    rng = ctx.rng("shifts")
    scfg, staff = ctx.cfg["shifts"], ctx.cfg["staff"]
    buffer = timedelta(minutes=scfg["buffer_minutes"])
    shifts = []
    for d in ctx.days():
        wd = WEEKDAYS[d.weekday()]
        for counter in COUNTERS:
            hours = ctx.hours(counter, d)
            if hours is None:
                continue
            pool = sorted(sid for sid, s in staff.items() if s["counter"] == counter)
            needed = scfg["staff_per_day"][counter].get(wd, 0)
            for slot, sid in enumerate(rng.sample(pool, min(needed, len(pool)))):
                start, end = shift_window(d, *hours, slot, scfg["max_shift_hours"], buffer)
                shifts.append({"staff_id": sid, "counter": counter, "shift_start": start, "shift_end": end})
        floater = scfg.get("floater")
        if floater and wd in floater["days"]:
            start_h, end_h = floater["days"][wd]
            shifts.append({
                "staff_id": floater["staff_id"],
                "counter": "both",
                "shift_start": datetime.combine(d, time(start_h)),
                "shift_end": datetime.combine(d, time(end_h)),
            })
    shifts.sort(key=lambda s: (s["shift_start"], s["staff_id"]))
    for i, s in enumerate(shifts, 1):
        s["shift_id"] = f"SH{i:04d}"
        s["role"] = staff[s["staff_id"]]["role"]
        s["hourly_rate"] = to_cents(staff[s["staff_id"]]["hourly_rate"])
    return shifts


def staff_on_duty(rng: random.Random, shifts_by_date: dict, ts: datetime, counter: str) -> str | None:
    on = [s for s in shifts_by_date.get(ts.date(), []) if s["shift_start"] <= ts < s["shift_end"]]
    pool = [s for s in on if s["counter"] in (counter, "both")] or on
    return rng.choice(pool)["staff_id"] if pool else None


# --------------------------------------------------------------------------
# Visits: each kind of visit is its own function
# --------------------------------------------------------------------------

@dataclass
class Visit:
    ts: datetime
    kind: str          # cafe, shop, repair_pickup, plan_purchase, gift_card_purchase
    counter: str       # counter where the ticket is rung
    person: Person
    work_order: dict | None = None
    bike: dict | None = None
    recipient: Person | None = None


def generate_cafe_visits(ctx: Context, people: list[Person], cards: CardRegistry) -> list[Visit]:
    rng = ctx.rng("cafe_visits")
    walk_in_share = ctx.cfg["visits"]["cafe_walk_in_share"] * ctx.hidden("h11")
    weights = [p.cafe_weight for p in people]
    visits = []
    for d in ctx.days():
        if not ctx.is_open("cafe", d):
            continue
        for _ in range(poisson(rng, ctx.daily_rate("cafe_visits", "cafe", d) * ctx.hidden("h13"))):
            ts = random_time(rng, ctx, "cafe", d)
            if rng.random() < walk_in_share:
                person = new_walk_in(ctx, rng, cards)
            else:
                person = rng.choices(people, weights)[0]
            visits.append(Visit(ts, "cafe", "cafe", person))
    return visits


def generate_shop_visits(ctx: Context, people: list[Person], cards: CardRegistry) -> list[Visit]:
    rng = ctx.rng("shop_visits")
    account_share = ctx.cfg["visits"]["shop_account_share"]
    accounts = [p for p in people if p.customer]
    visits = []
    for d in ctx.days():
        if not ctx.is_open("shop", d):
            continue
        for _ in range(poisson(rng, ctx.daily_rate("shop_visits", "shop", d) * ctx.hidden("h14"))):
            ts = random_time(rng, ctx, "shop", d)
            existing = [p for p in accounts if p.customer["created_at"] <= ts]
            if existing and rng.random() < account_share:
                person = rng.choice(existing)
            else:
                person = new_walk_in(ctx, rng, cards)
            visits.append(Visit(ts, "shop", "shop", person))
    return visits


def generate_repairs(ctx: Context, people: list[Person], bikes_by_customer: dict) -> tuple[list[dict], list[Visit]]:
    """Work orders from drop-off to pickup. Pickups become register visits."""
    rng = ctx.rng("repairs")
    rcfg = ctx.cfg["repairs"]
    mechanics = sorted(sid for sid, s in ctx.cfg["staff"].items() if s["role"] == "mechanic")
    type_weights = {k: v["weight"] for k, v in rcfg["service_types"].items()}
    work_orders, visits = [], []
    for d in ctx.days():
        if not ctx.is_open("shop", d):
            continue
        for _ in range(poisson(rng, ctx.daily_rate("repair_dropoffs", "shop", d) * ctx.hidden("h15"))):
            dropped = random_time(rng, ctx, "shop", d)
            candidates = accounts_with_bikes(people, bikes_by_customer, dropped)
            if not candidates:
                continue
            person = rng.choice(candidates)
            bike = rng.choice(eligible_bikes(bikes_by_customer, person.customer["customer_id"], dropped))
            service_type = weighted_choice(rng, type_weights)
            lo, hi = rcfg["labor_hours_jitter"]
            hours = rcfg["service_types"][service_type]["labor_hours"] * rng.uniform(lo, hi)
            wo = {
                "customer_id": person.customer["customer_id"],
                "bike_id": bike["bike_id"],
                "service_type": service_type,
                "dropped_off_at": dropped,
                "completed_at": None,
                "picked_up_at": None,
                "labor_hours": Decimal(round(hours * 20) / 20).quantize(Decimal("0.01")),
                "mechanic_staff_id": rng.choice(mechanics),
                "pickup_ticket": None,
            }
            work_orders.append(wo)

            done_day = ctx.next_open_day("shop", d + timedelta(days=rng.choice(rcfg["turnaround_days"])))
            if done_day > ctx.end:
                continue
            wo["completed_at"] = random_time(rng, ctx, "shop", done_day)

            pickup_day = ctx.next_open_day("shop", done_day + timedelta(days=rng.choice(rcfg["pickup_delay_days"])))
            picked = random_time(rng, ctx, "shop", pickup_day)
            if picked <= wo["completed_at"]:
                pickup_day = ctx.next_open_day("shop", done_day + timedelta(days=1))
                picked = random_time(rng, ctx, "shop", pickup_day)
            if pickup_day > ctx.end:
                continue
            wo["picked_up_at"] = picked
            visits.append(Visit(picked, "repair_pickup", "shop", person, work_order=wo))
    work_orders.sort(key=lambda w: w["dropped_off_at"])
    for i, wo in enumerate(work_orders, 1):
        wo["work_order_id"] = f"W{i:04d}"
    return work_orders, visits


def generate_plan_sales(ctx: Context, people: list[Person], bikes_by_customer: dict) -> list[Visit]:
    rng = ctx.rng("service_plan_sales")
    visits = []
    for d in ctx.days():
        if not ctx.is_open("shop", d):
            continue
        for _ in range(poisson(rng, ctx.daily_rate("service_plan_sales", "shop", d))):
            ts = random_time(rng, ctx, "shop", d)
            candidates = accounts_with_bikes(people, bikes_by_customer, ts)
            if not candidates:
                continue
            person = rng.choice(candidates)
            bike = rng.choice(eligible_bikes(bikes_by_customer, person.customer["customer_id"], ts))
            visits.append(Visit(ts, "plan_purchase", "shop", person, bike=bike))
    return visits


def generate_gift_card_sales(ctx: Context, people: list[Person]) -> list[Visit]:
    rng = ctx.rng("gift_card_sales")
    visits = []
    for d in ctx.days():
        open_counters = [c for c in COUNTERS if ctx.is_open(c, d)]
        if not open_counters:
            continue
        for _ in range(poisson(rng, ctx.daily_rate("gift_card_sales", None, d))):
            counter = rng.choice(open_counters)
            ts = random_time(rng, ctx, counter, d)
            visits.append(Visit(ts, "gift_card_purchase", counter, rng.choice(people), recipient=rng.choice(people)))
    return visits


# --------------------------------------------------------------------------
# Baskets: what each kind of visit buys
# --------------------------------------------------------------------------

@dataclass
class LedgerState:
    service_plans: list[dict] = field(default_factory=list)
    gift_cards: list[dict] = field(default_factory=list)


def catalog_line(ctx: Context, sku: str, quantity: int = 1, **links) -> dict:
    item = ctx.cfg["catalog"][sku]
    return {
        "sku": sku,
        "item_name": item["name"],
        "register_category": item["register_category"],
        "business": item["business"],
        "quantity": quantity,
        "unit_price": to_cents(item["price"]),
        "taxable": item["taxable"],
        **links,
    }


def pick_items(ctx: Context, rng: random.Random, business: str, count: int) -> list[dict]:
    weights = {sku: it["weight"] for sku, it in ctx.cfg["catalog"].items() if it["business"] == business}
    second_unit_rate = ctx.cfg["visits"]["second_unit_rate"] * ctx.hidden("h01")
    chosen: dict[str, int] = {}
    for _ in range(count):
        sku = weighted_choice(rng, weights)
        chosen[sku] = chosen.get(sku, 0) + (2 if rng.random() < second_unit_rate else 1)
    return [catalog_line(ctx, sku, qty) for sku, qty in chosen.items()]


def maybe_misc_line(ctx: Context, rng: random.Random, business: str) -> list[dict]:
    if rng.random() >= ctx.cfg["visits"]["misc_line_rate"] * ctx.hidden("h03"):
        return []
    sku = next(k for k, v in ctx.cfg["open_items"].items() if v["business"] == business)
    item = ctx.cfg["open_items"][sku]
    lo, hi = (to_cents(x) for x in item["price_range"])
    return [{
        "sku": sku,
        "item_name": item["name"],
        "register_category": item["register_category"],
        "business": item["business"],
        "quantity": 1,
        "unit_price": rng.randint(lo, hi),
        "taxable": item["taxable"],
    }]


def basket_cafe(ctx: Context, rng: random.Random, visit: Visit, state: LedgerState) -> list[dict]:
    lines = pick_items(ctx, rng, "cafe", weighted_choice(rng, ctx.cfg["visits"]["cafe_items_per_visit"]))
    if rng.random() < ctx.cfg["visits"]["cross_counter_add_rate"]["cafe_visit"] * ctx.hidden("h09") and ctx.is_open_at("shop", visit.ts):
        lines += pick_items(ctx, rng, "shop", 1)
    return lines + maybe_misc_line(ctx, rng, "cafe")


def basket_shop(ctx: Context, rng: random.Random, visit: Visit, state: LedgerState) -> list[dict]:
    lines = pick_items(ctx, rng, "shop", weighted_choice(rng, ctx.cfg["visits"]["shop_items_per_visit"]))
    if rng.random() < ctx.cfg["visits"]["cross_counter_add_rate"]["shop_visit"] * ctx.hidden("h02") and ctx.is_open_at("cafe", visit.ts):
        lines += pick_items(ctx, rng, "cafe", 1)
    return lines + maybe_misc_line(ctx, rng, "shop")


def basket_repair_pickup(ctx: Context, rng: random.Random, visit: Visit, state: LedgerState) -> list[dict]:
    rcfg = ctx.cfg["repairs"]
    wo = visit.work_order
    stype = rcfg["service_types"][wo["service_type"]]
    lines = [{
        "sku": f"LABOR-{wo['service_type'].upper()}",
        "item_name": stype["name"],
        "register_category": "repair_labor",
        "business": "shop",
        "quantity": 1,
        "unit_price": to_cents(stype["labor_price"]),
        "taxable": rcfg["labor_taxable"],
        "work_order": wo,
    }]
    parts: dict[str, int] = {}
    extra = [weighted_choice(rng, rcfg["repair_part_weights"]) for _ in range(rng.choice(rcfg["extra_parts_per_repair"]))]
    for sku in list(stype["required_parts"]) + extra:
        parts[sku] = parts.get(sku, 0) + 1
    lines += [catalog_line(ctx, sku, qty, work_order=wo) for sku, qty in parts.items()]
    if rng.random() < ctx.cfg["visits"]["cross_counter_add_rate"]["repair_pickup"] * ctx.hidden("h06") and ctx.is_open_at("cafe", visit.ts):
        lines += pick_items(ctx, rng, "cafe", 1)
    return lines


def basket_plan_purchase(ctx: Context, rng: random.Random, visit: Visit, state: LedgerState) -> list[dict]:
    sp = ctx.cfg["service_plan"]
    starts_on = visit.ts.date()
    plan = {
        "service_plan_id": f"SP{len(state.service_plans) + 1:04d}",
        "customer_id": visit.person.customer["customer_id"],
        "bike_id": visit.bike["bike_id"],
        "purchased_at": visit.ts,
        "starts_on": starts_on,
        "ends_on": add_months(starts_on, sp["term_months"]) - timedelta(days=1),
        "price": to_cents(sp["price"]),
    }
    line = {
        "sku": sp["sku"],
        "item_name": sp["name"],
        "register_category": sp["register_category"],
        "business": sp["business"],
        "quantity": 1,
        "unit_price": plan["price"],
        "taxable": sp["taxable"],
        "service_plan": plan,
    }
    plan["line"] = line
    state.service_plans.append(plan)
    return [line]


def basket_gift_card_purchase(ctx: Context, rng: random.Random, visit: Visit, state: LedgerState) -> list[dict]:
    gc = ctx.cfg["gift_cards"]
    amount = to_cents(weighted_choice(rng, gc["denominations"]))
    card = {
        "gift_card_id": f"GC{len(state.gift_cards) + 1:04d}",
        "sold_at": visit.ts,
        "balance": amount,
        "holder": visit.recipient,
    }
    state.gift_cards.append(card)
    return [{
        "sku": gc["sku"],
        "item_name": gc["name"],
        "register_category": gc["register_category"],
        "business": visit.counter,    # credited to the counter that sold the card
        "quantity": 1,
        "unit_price": amount,
        "taxable": False,
        "gift_card_id": card["gift_card_id"],
    }]


BASKETS = {
    "cafe": basket_cafe,
    "shop": basket_shop,
    "repair_pickup": basket_repair_pickup,
    "plan_purchase": basket_plan_purchase,
    "gift_card_purchase": basket_gift_card_purchase,
}


# --------------------------------------------------------------------------
# Tickets: pricing, payment, staff, refunds
# --------------------------------------------------------------------------

def price_lines(ctx: Context, lines: list[dict]) -> None:
    for line in lines:
        line["line_amount"] = line["unit_price"] * line["quantity"]
        line["tax_amount"] = tax_cents(line["line_amount"], line["taxable"], ctx.tax_rate)


def choose_payment(ctx: Context, rng: random.Random, visit: Visit, total: int, state: LedgerState):
    """Returns (payment_method, card_token, gift_card_id). One tender per ticket."""
    pay = ctx.cfg["payments"]
    if visit.kind != "gift_card_purchase":
        usable = [
            g for g in state.gift_cards
            if g["holder"] is visit.person and g["sold_at"] < visit.ts and g["balance"] >= total
        ]
        if usable and rng.random() < pay["gift_card_redeem_rate"] * ctx.hidden("h05"):
            usable[0]["balance"] -= total
            return "gift_card", None, usable[0]["gift_card_id"]
    if not visit.person.cards or rng.random() < pay["card_holder_cash_rate"][visit.counter] * ctx.hidden("h07"):
        return "cash", None, None
    return "card", rng.choice(visit.person.cards), None


def attached_customer(ctx: Context, rng: random.Random, visit: Visit) -> str | None:
    """Accounts are attached at the shop counter. Repairs and plans always need one."""
    c = visit.person.customer
    if visit.counter != "shop" or c is None or c["created_at"] > visit.ts:
        return None
    if visit.kind in ("repair_pickup", "plan_purchase"):
        return c["customer_id"]
    return c["customer_id"] if rng.random() < ctx.cfg["visits"]["shop_account_lookup_rate"] * ctx.hidden("h10") else None


def build_tickets(ctx: Context, visits: list[Visit], shifts_by_date: dict, state: LedgerState) -> list[dict]:
    rng_basket = ctx.rng("baskets")
    rng_pay = ctx.rng("payments")
    rng_staff = ctx.rng("staffing")
    rng_lookup = ctx.rng("account_lookup")
    tickets = []
    for visit in sorted(visits, key=lambda v: (v.ts, v.kind)):
        lines = BASKETS[visit.kind](ctx, rng_basket, visit, state)
        price_lines(ctx, lines)
        total = sum(l["line_amount"] + l["tax_amount"] for l in lines)
        method, token, gift_card_id = choose_payment(ctx, rng_pay, visit, total, state)
        ticket = {
            "created_at": visit.ts,
            "staff_id": staff_on_duty(rng_staff, shifts_by_date, visit.ts, visit.counter),
            "customer_id": attached_customer(ctx, rng_lookup, visit),
            "ticket_type": "sale",
            "refund_of": None,
            "payment_method": method,
            "card_token": token,
            "gift_card_id": gift_card_id,
            "counter": visit.counter,
            "lines": lines,
        }
        if visit.work_order is not None:
            visit.work_order["pickup_ticket"] = ticket
        tickets.append(ticket)
    return tickets


def generate_refunds(ctx: Context, tickets: list[dict], shifts_by_date: dict) -> list[dict]:
    """Return of one unit of merchandise bought at the shop counter, same tender."""
    rng = ctx.rng("refunds")
    rcfg = ctx.cfg["refunds"]
    refunds = []
    for t in tickets:
        if t["counter"] != "shop" or t["payment_method"] == "gift_card":
            continue
        eligible = [
            l for l in t["lines"]
            if l["register_category"] in ("parts", "accessories") and l.get("work_order") is None
        ]
        if not eligible or rng.random() >= rcfg["rate"] * ctx.hidden("h08"):
            continue
        day = ctx.next_open_day("shop", t["created_at"].date() + timedelta(days=rng.randint(*rcfg["delay_days"])))
        if day > ctx.end:
            continue
        ts = random_time(rng, ctx, "shop", day)
        original = rng.choice(eligible)
        line = {k: original[k] for k in ("sku", "item_name", "register_category", "business", "unit_price", "taxable")}
        line["quantity"] = -1
        price_lines(ctx, [line])
        refunds.append({
            "created_at": ts,
            "staff_id": staff_on_duty(rng, shifts_by_date, ts, "shop"),
            "customer_id": t["customer_id"],
            "ticket_type": "refund",
            "refund_of": t,
            "payment_method": t["payment_method"],
            "card_token": t["card_token"],
            "gift_card_id": None,
            "counter": "shop",
            "lines": [line],
        })
    return refunds


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def assign_ticket_ids(tickets: list[dict]) -> None:
    tickets.sort(key=lambda t: (t["created_at"], t["ticket_type"]))
    for i, t in enumerate(tickets, 1):
        t["ticket_id"] = f"T{i:05d}"
        for n, line in enumerate(t["lines"], 1):
            line["line_number"] = n
            line["ticket_line_id"] = f"{t['ticket_id']}-{n:02d}"


def ticket_rows(tickets: list[dict]) -> tuple[list[dict], list[dict]]:
    headers, lines = [], []
    for t in tickets:
        subtotal = sum(l["line_amount"] for l in t["lines"])
        tax = sum(l["tax_amount"] for l in t["lines"])
        headers.append({
            "ticket_id": t["ticket_id"],
            "created_at": t["created_at"],
            "staff_id": t["staff_id"],
            "customer_id": t["customer_id"],
            "ticket_type": t["ticket_type"],
            "refund_of_ticket_id": t["refund_of"]["ticket_id"] if t["refund_of"] else None,
            "payment_method": t["payment_method"],
            "card_token": t["card_token"],
            "gift_card_id": t["gift_card_id"],
            "subtotal": to_money(subtotal),
            "tax": to_money(tax),
            "total": to_money(subtotal + tax),
        })
        for l in t["lines"]:
            wo, plan = l.get("work_order"), l.get("service_plan")
            lines.append({
                "ticket_line_id": l["ticket_line_id"],
                "ticket_id": t["ticket_id"],
                "line_number": l["line_number"],
                "sku": l["sku"],
                "item_name": l["item_name"],
                "register_category": l["register_category"],
                "business": l["business"],
                "quantity": l["quantity"],
                "unit_price": to_money(l["unit_price"]),
                "line_amount": to_money(l["line_amount"]),
                "taxable": l["taxable"],
                "tax_amount": to_money(l["tax_amount"]),
                "work_order_id": wo["work_order_id"] if wo else None,
                "service_plan_id": plan["service_plan_id"] if plan else None,
                "gift_card_id": l.get("gift_card_id"),
            })
    return headers, lines


def write_parquet(tables: dict[str, list[dict]]) -> None:
    POS_DIR.mkdir(parents=True, exist_ok=True)
    for old in POS_DIR.glob("*.parquet"):
        old.unlink()
    con = duckdb.connect()
    con.execute("SET threads = 1")   # keeps row order and file bytes stable
    for name, rows in tables.items():
        cols = SCHEMAS[name]
        con.execute(f"CREATE TABLE {name} ({', '.join(f'{c} {t}' for c, t in cols.items())})")
        if rows:
            con.executemany(
                f"INSERT INTO {name} VALUES ({', '.join('?' for _ in cols)})",
                [[row[c] for c in cols] for row in rows],
            )
        con.execute(f"COPY {name} TO '{(POS_DIR / f'{name}.parquet').as_posix()}' (FORMAT parquet)")
        print(f"  {name:<18} {len(rows):>6} rows")
    con.close()


def main() -> None:
    ctx = load_inputs()
    print(f"Seed {ctx.seed}, {ctx.start} to {ctx.end}")

    customers = build_customers(ctx)
    bikes = build_bikes(ctx, customers)
    bikes_by_customer: dict[str, list[dict]] = {}
    for b in bikes:
        bikes_by_customer.setdefault(b["customer_id"], []).append(b)

    cards = CardRegistry(ctx.seed)
    people = build_people(ctx, customers, cards)
    shifts = build_shifts(ctx)
    shifts_by_date: dict[date, list[dict]] = {}
    for s in shifts:
        shifts_by_date.setdefault(s["shift_start"].date(), []).append(s)

    work_orders, pickup_visits = generate_repairs(ctx, people, bikes_by_customer)
    visits = (
        generate_cafe_visits(ctx, people, cards)
        + generate_shop_visits(ctx, people, cards)
        + pickup_visits
        + generate_plan_sales(ctx, people, bikes_by_customer)
        + generate_gift_card_sales(ctx, people)
    )

    state = LedgerState()
    tickets = build_tickets(ctx, visits, shifts_by_date, state)
    tickets += generate_refunds(ctx, tickets, shifts_by_date)
    assign_ticket_ids(tickets)
    headers, lines = ticket_rows(tickets)

    for wo in work_orders:
        wo["pickup_ticket_id"] = wo["pickup_ticket"]["ticket_id"] if wo["pickup_ticket"] else None
    for plan in state.service_plans:
        plan["purchase_ticket_line_id"] = plan["line"]["ticket_line_id"]
        plan["price"] = to_money(plan["price"])
    for s in shifts:
        s["hourly_rate"] = to_money(s["hourly_rate"])

    # The register only knows tokens it has seen on a ticket or saved to an account.
    used = {t["card_token"] for t in tickets if t["card_token"]}
    card_rows = [c for c in cards.rows if c["customer_id"] or c["card_token"] in used]

    tables = {
        "customers": customers,
        "bikes": bikes,
        "card_tokens": card_rows,
        "pos_tickets": headers,
        "pos_ticket_lines": lines,
        "work_orders": work_orders,
        "service_plans": state.service_plans,
        "staff_shifts": shifts,
    }
    print(f"Writing {POS_DIR.relative_to(REPO)}/")
    write_parquet(tables)

    # The books are written from exactly the rows the register exported.
    write_ledger(ctx, tables, REPO)


if __name__ == "__main__":
    main()
