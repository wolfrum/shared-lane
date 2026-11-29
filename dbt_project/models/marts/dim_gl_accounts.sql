-- One row per account in the chart of accounts.
with

accounts as (
    select * from {{ ref('stg_books__gl_accounts') }}
)

select
    account_name,
    account_type,

    -- Income and expense accounts name the business at the second level:
    -- shop, cafe, or shared (costs not yet allocated). Null for balance sheet accounts.
    business,

    case
        when account_type in ('Income', 'Expenses') then 'income_statement'
        else 'balance_sheet'
    end                                                as financial_statement,

    -- Beancount stores debits as positive amounts and credits as negative.
    case
        when account_type in ('Assets', 'Expenses') then 'debit'
        else 'credit'
    end                                                as normal_balance,

    account_metadata ->> 'description'                 as description,
    opened_on,
    closed_on
from accounts
