# Data generator

`generate.py` writes Shared Lane's two source systems:

- **The register**: the raw tables a point-of-sale system would export, as parquet in `data/raw/pos/`.
- **The books**: the Beancount ledger at `books/ledger.beancount`, built by `ledger.py` from exactly the register rows written in the same run. See [books/README.md](../books/README.md).

The output is synthetic and placeholder-sized: about three months and a few hundred to a thousand rows per table.

```
python generator/generate.py      # writes data/raw/pos/*.parquet and books/ledger.beancount
python scripts/load.py            # builds data/shared_lane.duckdb from the parquet
```

## Inputs

| File | What it holds | Committed |
|---|---|---|
| `config/generator.yaml` | Public parameters: seed, date range, opening hours, volumes, seasonality, catalog, prices, staff, tax rate | Yes |
| `private/truth.yaml` | The season's hidden parameters | No (local only) |
| `config/truth.example.yaml` | A neutral stand-in for the hidden parameters | Yes |

The generator uses `private/truth.yaml` when it exists and falls back to `config/truth.example.yaml` otherwise. It prints which one it used. The real hidden parameters are published at the end of each season.

## Determinism

The same config always produces byte-identical parquet files. Every behavior draws from its own named random stream (`customers`, `cafe_visits`, `repairs`, `payments`, and so on), each seeded from `seed` in the config. That means changing one behavior doesn't reshuffle the others. Parquet is written by DuckDB with a single thread so row order is stable.

CI never runs the generator. It works from the committed parquet files.

## Output tables (`data/raw/pos/`)

All timestamps are local store time, kept at full timestamp grain. Money is `DECIMAL(10,2)` in USD.

| Table | Grain | Notes |
|---|---|---|
| `customers` | One row per shop account | Synthetic names. Some accounts predate the date range. |
| `bikes` | One row per bike on file | Linked to `customers`. |
| `card_tokens` | One row per hashed card the register has seen | `customer_id` is set only when the card is saved to an account. |
| `pos_tickets` | One row per ticket | One register serves both counters. `ticket_type` is `sale` or `refund`. One tender per ticket: `card`, `cash` or `gift_card`. |
| `pos_ticket_lines` | One row per line on a ticket | `register_category` is the button it was rung under. `business` is the business the item belongs to (`shop` or `cafe`). Gift card sales are credited to the counter that sold the card. One ticket can mix businesses. |
| `work_orders` | One row per repair job | Drop-off, completion and pickup timestamps. Jobs still open at the end of the range have nulls. |
| `service_plans` | One row per annual plan sold | Links to the ticket line that sold it. |
| `staff_shifts` | One row per shift | `counter` is `shop`, `cafe` or `both`. Includes the hourly rate. |

## How the pieces fit

1. **People.** Shop account holders (with bikes and sometimes saved cards), anonymous café regulars, and one-time walk-ins created on the fly.
2. **Shifts.** Built from opening hours and staffing levels. Every ticket is rung by someone on shift.
3. **Visits.** Each kind of visit has its own generator function: `generate_cafe_visits`, `generate_shop_visits`, `generate_repairs` (pickups become visits), `generate_plan_sales`, `generate_gift_card_sales`. Volumes follow month, weekday and hour-of-day seasonality.
4. **Baskets.** Each kind of visit has its own basket function in `BASKETS`, which decides what lands on the ticket.
5. **Tickets.** Lines are priced and taxed, then a tender is chosen. Gift cards are redeemed only when the balance covers the whole ticket.
6. **Refunds.** `generate_refunds` returns one unit of merchandise from some shop counter sales, on the original tender.

## Extending it

- **New behavior:** add a function with its own `ctx.rng("<name>")` stream and hook it into `main()`. Existing streams are unaffected.
- **New visit kind:** add a `generate_*` function that returns `Visit` objects and a basket function registered in `BASKETS`.
- **New parameter:** put its public value in `config/generator.yaml`. Hidden parameters are generic multipliers (`h01`, `h02`, …), each scaling one public rate through `ctx.hidden("hNN")`, and many rates have one, so the code doesn't reveal which ones matter. To add one, extend `HIDDEN_KEYS` in `generate.py` and add the key with `1.0` (no change) to `config/truth.example.yaml`. The generator refuses a truth file whose keys don't match.

## Not modeled yet

Placeholder simplifications, each a candidate for later work:

- Service plan benefits (the plan is sold, but nothing is redeemed against it).
- Repair jobs dropped off before the date range starts.
- Split tenders, including partial gift card redemptions.
- Staff breaks, holidays and closures.
