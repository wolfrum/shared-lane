"""The books: a Beancount ledger written from the register data.

Builds books/ledger.beancount from the same rows the generator writes to
data/raw/pos/, plus the `books` section of config/generator.yaml.

Accrual basis, USD, double-entry. Every transaction carries a `source`
metadata field saying what produced it. The register reaches the books only
as one summary entry per day, by register category: the books never see
individual tickets or customers.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# Order of transactions that share a date, so the file reads like a day's work.
SOURCE_ORDER = [
    "opening_balance",
    "rent",
    "card_settlement",
    "cash_deposit",
    "vendor_payment",
    "payroll_payment",
    "sales_tax_remittance",
    "inventory_purchase",
    "register_summary",
    "cogs",
    "payroll",
    "utilities_bill",
    "revenue_recognition",
    "month_end_close",
]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def cents(value) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_UP))


def round_cents(value: Decimal) -> int:
    return int(value.to_integral_value(ROUND_HALF_UP))


def fmt(amount: int) -> str:
    return f"{Decimal(amount).scaleb(-2):.2f}"


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def months(start: date, end: date):
    """(year, month) for every month that overlaps the date range."""
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def next_month_day(year: int, month: int, day: int) -> date:
    y, m = (year + 1, 1) if month == 12 else (year, month + 1)
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


@dataclass
class Txn:
    date: date
    source: str
    narration: str
    payee: str | None = None
    postings: list[tuple[str, int, dict]] = field(default_factory=list)

    def post(self, account: str, amount: int, **meta) -> "Txn":
        if amount:
            self.postings.append((account, amount, meta))
        return self


# --------------------------------------------------------------------------
# Entries
# --------------------------------------------------------------------------

def opening_balances(b: dict, start: date) -> list[Txn]:
    txn = Txn(start, "opening_balance", "Opening balances")
    for account, amount in b["opening_balances"].items():
        txn.post(account, cents(amount))
    return [txn]


def register_summaries(b: dict, tickets: list[dict], lines: list[dict]):
    """One entry per day: tenders in, sales by register category, refunds, tax.

    Returns the entries, cash taken per day, card activity per day, and net
    sales tax per month.
    """
    category_accounts = b["register_category_accounts"]
    refund_accounts = b["refund_accounts"]
    by_ticket = {t["ticket_id"]: t for t in tickets}

    days: dict[date, dict] = defaultdict(lambda: {
        "tenders": defaultdict(int), "sales": defaultdict(int), "refunds": defaultdict(int), "tax": 0,
    })
    for t in tickets:
        days[t["created_at"].date()]["tenders"][t["payment_method"]] += cents(t["total"])
    for line in lines:
        ticket = by_ticket[line["ticket_id"]]
        day = days[ticket["created_at"].date()]
        category = line["register_category"]
        if category not in category_accounts:
            raise SystemExit(f"Register category '{category}' has no GL account in books.register_category_accounts")
        bucket = "refunds" if ticket["ticket_type"] == "refund" else "sales"
        if bucket == "refunds" and category not in refund_accounts:
            raise SystemExit(f"Refund in register category '{category}' has no account in books.refund_accounts")
        day[bucket][category] += cents(line["line_amount"])
        day["tax"] += cents(line["tax_amount"])

    txns, cash_by_day, tax_by_month = [], {}, defaultdict(int)
    for d in sorted(days):
        day = days[d]
        txn = Txn(d, "register_summary", f"Register summary {d}")
        for tender in sorted(day["tenders"]):
            txn.post(b["tender_accounts"][tender], day["tenders"][tender], tender=tender)
        for category in sorted(day["sales"]):
            txn.post(category_accounts[category], -day["sales"][category], register_category=category)
        for category in sorted(day["refunds"]):
            # Refund line amounts are negative, so this posts a debit.
            txn.post(refund_accounts[category], -day["refunds"][category], register_category=category)
        txn.post(b["sales_tax_account"], -day["tax"])
        txns.append(txn)
        cash_by_day[d] = day["tenders"].get("cash", 0)
        tax_by_month[(d.year, d.month)] += day["tax"]
    return txns, cash_by_day, tax_by_month


def cogs_entries(b: dict, catalog: dict, tickets: list[dict], lines: list[dict]):
    """Daily cost of goods sold at catalog cost. Returned goods go back to stock."""
    day_of = {t["ticket_id"]: t["created_at"].date() for t in tickets}
    by_day: dict[date, dict] = defaultdict(lambda: defaultdict(int))
    for line in lines:
        rule = b["cogs"].get(line["register_category"])
        if rule is None:
            continue
        if line["sku"] not in catalog:
            raise SystemExit(f"No unit cost for {line['sku']} in register category {line['register_category']}")
        cost = cents(catalog[line["sku"]]["unit_cost"]) * line["quantity"]
        by_day[day_of[line["ticket_id"]]][(rule["expense"], rule["inventory"])] += cost

    txns, cost_by_inventory_day = [], defaultdict(int)
    for d in sorted(by_day):
        txn = Txn(d, "cogs", f"Cost of goods sold {d}")
        for (expense, inventory), cost in sorted(by_day[d].items()):
            txn.post(expense, cost).post(inventory, -cost)
            cost_by_inventory_day[(inventory, d)] += cost
        txns.append(txn)
    return txns, cost_by_inventory_day


def card_settlements(b: dict, tickets: list[dict], end: date) -> list[Txn]:
    """The processor deposits each day's card total, less fees, a day later."""
    cp = b["card_processing"]
    rate, per_txn = Decimal(str(cp["rate"])), cents(cp["per_transaction"])
    clearing = b["tender_accounts"]["card"]
    by_day: dict[date, list[int]] = defaultdict(lambda: [0, 0])   # [net card total, fees]
    for t in tickets:
        if t["payment_method"] != "card":
            continue
        total = cents(t["total"])
        day = by_day[t["created_at"].date()]
        day[0] += total
        if t["ticket_type"] == "sale":
            day[1] += round_cents(Decimal(total) * rate) + per_txn
    txns = []
    for d in sorted(by_day):
        net, fees = by_day[d]
        settled = d + timedelta(days=cp["settlement_days"])
        if settled > end:
            continue      # still in clearing at the end of the range
        txns.append(
            Txn(settled, "card_settlement", f"Card settlement for {d}", payee="Card processor")
            .post(b["bank_account"], net - fees)
            .post(cp["fee_account"], fees)
            .post(clearing, -net)
        )
    return txns


def cash_deposits(b: dict, cash_by_day: dict, start: date, end: date) -> list[Txn]:
    """Weekly deposit of everything in the drawer through the previous day."""
    cash = b["tender_accounts"]["cash"]
    txns, drawer, d = [], 0, start
    while d <= end:
        if WEEKDAYS[d.weekday()] == b["cash_deposit_weekday"] and drawer > 0:
            txns.append(
                Txn(d, "cash_deposit", "Cash deposit").post(b["bank_account"], drawer).post(cash, -drawer)
            )
            drawer = 0
        drawer += cash_by_day.get(d, 0)
        d += timedelta(days=1)
    return txns


def inventory_purchases(rng, b: dict, cost_by_inventory_day: dict, start: date, end: date) -> list[Txn]:
    """Weekly restock on account, sized to last week's cost of goods; paid on terms."""
    txns, d = [], start
    while d <= end:
        for _, p in sorted(b["inventory_purchases"].items()):
            if WEEKDAYS[d.weekday()] != p["weekday"]:
                continue
            used = sum(cost_by_inventory_day.get((p["inventory_account"], d - timedelta(days=k)), 0) for k in range(1, 8))
            if used <= 0:
                continue
            factor = Decimal(str(round(rng.uniform(*p["cover_factor"]), 4)))
            amount = round_cents(Decimal(used) * factor)
            txns.append(
                Txn(d, "inventory_purchase", "Inventory purchase", payee=p["payee"])
                .post(p["inventory_account"], amount)
                .post("Liabilities:AccountsPayable", -amount)
            )
            paid = d + timedelta(days=p["payment_terms_days"])
            if paid <= end:
                txns.append(
                    Txn(paid, "vendor_payment", f"Payment for purchase of {d}", payee=p["payee"])
                    .post("Liabilities:AccountsPayable", amount)
                    .post(b["bank_account"], -amount)
                )
        d += timedelta(days=1)
    return txns


def rent_entries(b: dict, start: date, end: date) -> list[Txn]:
    r = b["rent"]
    txns = []
    for y, m in months(start, end):
        d = date(y, m, r["pay_day"])
        if start <= d <= end:
            amount = cents(r["monthly"])
            txns.append(
                Txn(d, "rent", f"Rent, {calendar.month_name[m]} {y}", payee="Landlord")
                .post(r["account"], amount)
                .post(b["bank_account"], -amount)
            )
    return txns


def utilities_entries(b: dict, start: date, end: date) -> list[Txn]:
    """Billed at month end (accrued to payables), paid the following month."""
    u = b["utilities"]
    txns = []
    for y, m in months(start, end):
        billed = month_end(y, m)
        if billed > end:
            continue
        amount = cents(u["monthly"][m])
        label = f"{calendar.month_name[m]} {y}"
        txns.append(
            Txn(billed, "utilities_bill", f"Utilities, {label}", payee="Utility company")
            .post(u["account"], amount)
            .post("Liabilities:AccountsPayable", -amount)
        )
        paid = next_month_day(y, m, u["pay_day"])
        if paid <= end:
            txns.append(
                Txn(paid, "vendor_payment", f"Payment for utilities, {label}", payee="Utility company")
                .post("Liabilities:AccountsPayable", amount)
                .post(b["bank_account"], -amount)
            )
    return txns


def payroll_entries(b: dict, shifts: list[dict], start: date, end: date) -> list[Txn]:
    """Semi-monthly: wages expensed at period end by counter, paid after a lag."""
    p = b["payroll"]
    wages_by_day: dict[date, dict] = defaultdict(lambda: defaultdict(int))
    for s in shifts:
        hours = Decimal((s["shift_end"] - s["shift_start"]).total_seconds()) / Decimal(3600)
        wages_by_day[s["shift_start"].date()][s["counter"]] += round_cents(hours * Decimal(str(s["hourly_rate"])) * 100)

    txns = []
    for y, m in months(start, end):
        for first, last in ((date(y, m, 1), date(y, m, 15)), (date(y, m, 16), month_end(y, m))):
            first, last = max(first, start), min(last, end)
            if first > last:
                continue
            totals: dict[str, int] = defaultdict(int)
            d = first
            while d <= last:
                for counter, amount in wages_by_day.get(d, {}).items():
                    totals[counter] += amount
                d += timedelta(days=1)
            gross = sum(totals.values())
            if not gross:
                continue
            txn = Txn(last, "payroll", f"Payroll, {first} to {last}")
            for counter in sorted(totals):
                txn.post(p["accounts"][counter], totals[counter], counter=counter)
            txns.append(txn.post("Liabilities:WagesPayable", -gross))
            paid = last + timedelta(days=p["pay_lag_days"])
            if paid <= end:
                txns.append(
                    Txn(paid, "payroll_payment", f"Pay wages, {first} to {last}", payee="Staff")
                    .post("Liabilities:WagesPayable", gross)
                    .post(b["bank_account"], -gross)
                )
    return txns


def sales_tax_remittances(b: dict, tax_by_month: dict, end: date) -> list[Txn]:
    txns = []
    for (y, m), amount in sorted(tax_by_month.items()):
        paid = next_month_day(y, m, b["sales_tax_remittance_day"])
        if paid <= end and amount:
            txns.append(
                Txn(paid, "sales_tax_remittance", f"Sales tax, {calendar.month_name[m]} {y}", payee="State tax agency")
                .post(b["sales_tax_account"], amount)
                .post(b["bank_account"], -amount)
            )
    return txns


def service_plan_recognition(b: dict, plans: list[dict], start: date, end: date) -> list[Txn]:
    """Plan revenue is earned evenly per day of the term and booked at each month end.

    Cumulative rounding keeps the total recognized equal to the plan price.
    """
    deferred = b["register_category_accounts"]["service_plan"]
    recognized: dict[str, int] = defaultdict(int)
    txns = []
    for y, m in months(start, end):
        close = month_end(y, m)
        if close > end:
            continue
        total = 0
        for plan in plans:
            term_days = (plan["ends_on"] - plan["starts_on"]).days + 1
            covered = max(0, min((min(close, plan["ends_on"]) - plan["starts_on"]).days + 1, term_days))
            earned = round_cents(Decimal(cents(plan["price"])) * covered / term_days)
            total += earned - recognized[plan["service_plan_id"]]
            recognized[plan["service_plan_id"]] = earned
        if total:
            txns.append(
                Txn(close, "revenue_recognition", f"Service plan revenue earned, {calendar.month_name[m]} {y}")
                .post(deferred, total)
                .post(b["service_plan_revenue_account"], -total)
            )
    return txns


def allocation_entries(b: dict, txns: list[Txn], start: date, end: date) -> list[Txn]:
    """Month-end close: move each shared cost booked in the month to shop and café."""
    a = b["allocation"]
    shop_share = Decimal(str(a["shares"]["shop"]))
    out = []
    for y, m in months(start, end):
        close = month_end(y, m)
        if close > end:
            continue
        txn = Txn(close, "month_end_close", f"Allocate shared costs, {calendar.month_name[m]} {y}")
        for shared, targets in a["accounts"].items():
            total = sum(
                amount for t in txns if (t.date.year, t.date.month) == (y, m)
                for account, amount, _ in t.postings if account == shared
            )
            shop = round_cents(Decimal(total) * shop_share)
            txn.post(targets["shop"], shop).post(targets["cafe"], total - shop).post(shared, -total)
        if txn.postings:
            out.append(txn)
    return out


# --------------------------------------------------------------------------
# Checks and output
# --------------------------------------------------------------------------

def check(b: dict, txns: list[Txn]) -> None:
    declared = set(b["accounts"])
    for t in txns:
        if sum(amount for _, amount, _ in t.postings) != 0:
            raise SystemExit(f"Unbalanced transaction: {t.date} {t.narration}")
        for account, _, _ in t.postings:
            if account not in declared:
                raise SystemExit(f"Account {account} is not in books.accounts")
    # Inventory can't go below zero at the end of any day.
    running: dict[str, int] = defaultdict(int)
    by_date: dict[date, list[Txn]] = defaultdict(list)
    for t in txns:
        by_date[t.date].append(t)
    for d in sorted(by_date):
        for t in by_date[d]:
            for account, amount, _ in t.postings:
                running[account] += amount
        for account, balance in running.items():
            if account.startswith("Assets:Inventory:") and balance < 0:
                raise SystemExit(f"{account} is negative on {d}; raise opening stock or purchases")


def render(b: dict, txns: list[Txn], start: date) -> str:
    out = [
        "; Shared Lane: the books.",
        "; Generated by generator/generate.py from config/generator.yaml.",
        "; Do not edit by hand. Change the generator or its config instead.",
        "",
        'option "title" "Shared Lane"',
        'option "operating_currency" "USD"',
        "",
        "; Chart of accounts (starter)",
    ]
    for account, description in b["accounts"].items():
        out.append(f"{start} open {account} USD")
        out.append(f'  description: "{description}"')
    out.append("")
    width = max(len(a) for a in b["accounts"]) + 2
    for t in sorted(txns, key=lambda t: (t.date, SOURCE_ORDER.index(t.source), t.narration)):
        header = f'{t.date} * "{t.payee}" "{t.narration}"' if t.payee else f'{t.date} * "{t.narration}"'
        out.append(header)
        out.append(f'  source: "{t.source}"')
        for account, amount, meta in t.postings:
            out.append(f"  {account:<{width}}{fmt(amount):>12} USD")
            for key, value in meta.items():
                out.append(f'    {key}: "{value}"')
        out.append("")
    return "\n".join(out)


def write_ledger(ctx, tables: dict[str, list[dict]], repo: Path) -> None:
    b = ctx.cfg["books"]
    start, end = ctx.start, ctx.end
    tickets, lines = tables["pos_tickets"], tables["pos_ticket_lines"]

    txns = opening_balances(b, start)
    summaries, cash_by_day, tax_by_month = register_summaries(b, tickets, lines)
    cogs, cost_by_inventory_day = cogs_entries(b, ctx.cfg["catalog"], tickets, lines)
    txns += summaries + cogs
    txns += card_settlements(b, tickets, end)
    txns += cash_deposits(b, cash_by_day, start, end)
    txns += inventory_purchases(ctx.rng("books_inventory_purchases"), b, cost_by_inventory_day, start, end)
    txns += rent_entries(b, start, end)
    txns += utilities_entries(b, start, end)
    txns += payroll_entries(b, tables["staff_shifts"], start, end)
    txns += sales_tax_remittances(b, tax_by_month, end)
    txns += service_plan_recognition(b, tables["service_plans"], start, end)
    txns += allocation_entries(b, txns, start, end)
    check(b, txns)

    path = repo / b["ledger_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(b, txns, start) + "\n", encoding="utf-8")
    print(f"Wrote {b['ledger_path']}: {len(txns)} transactions")
