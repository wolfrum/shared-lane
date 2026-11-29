# The books

`ledger.beancount` is Shared Lane's accounting system: a plain-text, double-entry [Beancount](https://beancount.github.io/) ledger. It's accrual basis, in USD.

**It is generated.** `generator/generate.py` writes it from the register data and the `books` section of `config/generator.yaml`. Never edit it by hand: change the generator or its config instead. It must always pass `bean-check`.

```
bean-check books/ledger.beancount     # validate
fava books/ledger.beancount           # browse: income statement, balance sheet, journal
```

## Chart of accounts (starter)

The chart is a **starter**, kept deliberately generic. It will grow as cases need it. Each account's `description` metadata explains what it holds.

For income and expenses, the second level names the business:

| Prefix | Meaning |
|---|---|
| `Income:Shop:…`, `Expenses:Shop:…` | The bike shop |
| `Income:Cafe:…`, `Expenses:Cafe:…` | The café |
| `Expenses:Shared:…` | Costs both businesses incur. Rent and utilities are booked here first, then allocated at month end. |

Balance sheet accounts cover the bank, the register drawer, card clearing, inventory for each business, payables, sales tax, gift cards, deferred service plan revenue, wages payable, and a capital account for each partner.

## Where entries come from

Every transaction has a `source` metadata field.

| `source` | What it records | Frequency |
|---|---|---|
| `opening_balance` | Starting cash, inventory and partner capital | Once |
| `register_summary` | The day's register activity: tenders in, sales by register category, refunds, sales tax | Daily |
| `cogs` | Cost of goods sold at catalog cost, by business | Daily |
| `card_settlement` | Processor deposits the day's card total, less fees | Daily, one day later |
| `cash_deposit` | Drawer cash taken to the bank | Weekly |
| `inventory_purchase` | Restocking on account | Weekly per business |
| `vendor_payment` | Paying a supplier or utility bill | On terms |
| `rent` | Rent paid | Monthly |
| `utilities_bill` | Utilities accrued at month end | Monthly |
| `payroll` | Wages earned in the pay period, by counter | Semi-monthly |
| `payroll_payment` | Wages paid | Semi-monthly |
| `sales_tax_remittance` | Last month's sales tax paid | Monthly |
| `revenue_recognition` | Service plan revenue earned during the month | Monthly |
| `month_end_close` | Shared rent and utilities allocated to shop and café | Monthly |

## Accounting rules

All of these are set in `config/generator.yaml` under `books`.

- **Register to books.** The books receive one summary entry per day, not individual tickets. Each register category maps to exactly one GL account (`register_category_accounts`). The books never see who bought what.
- **Refunds** post to a contra-revenue account (`refund_accounts`) instead of reducing the original sale.
- **Sales tax** is credited to `Liabilities:SalesTaxPayable`, never to revenue, and remitted the following month.
- **Gift cards.** A sale credits `Liabilities:GiftCards`. A redemption at either counter is a tender that debits it. Breakage (cards never redeemed) is not recognized yet.
- **Service plans.** Cash received upfront is credited to `Liabilities:DeferredRevenue:ServicePlans`. Revenue is earned evenly per day over the plan term and booked to `Income:Shop:ServicePlans` at each month end.
- **Payroll.** Wages are booked to the counter on the shift. Shifts covering both counters go to `Expenses:Shared:Wages`. Gross wages only: employer payroll taxes and withholding are not modeled yet.
- **Month-end allocation.** Shared rent and utilities are moved to shop and café using placeholder shares. The rule is business logic stored as an accounting entry: treat it as a judgment, not a fact. Shared wages and card fees are not allocated.

## Placeholders

These values are stand-ins, marked `PLACEHOLDER` in the config: the allocation shares, the account all `misc` sales map to, rent, utilities, card processing rates and opening balances. At the placeholder data volume, the business runs at a heavy loss. That is a sizing artifact, not an accounting error.

## Register vs books

Register sales and booked revenue differ for legitimate reasons: gift card sales, service plan deferrals, refunds and sales tax. Both numbers are right. Reconciling them is part of the data model, not an afterthought.
