-- One row per posting in the books, with its journal entry and account context.
with

postings as (
    select * from {{ ref('stg_books__gl_postings') }}
),

transactions as (
    select * from {{ ref('stg_books__gl_transactions') }}
),

accounts as (
    select * from {{ ref('dim_gl_accounts') }}
)

select
    postings.transaction_id || '-' || postings.posting_index   as posting_id,
    postings.transaction_id,
    postings.posting_index,
    transactions.transaction_date,
    transactions.source,
    transactions.payee,
    transactions.narration,
    postings.account_name,
    accounts.account_type,
    accounts.business,
    accounts.financial_statement,
    postings.amount,
    postings.currency,

    -- Posting tags written by the generator, when present.
    postings.posting_metadata ->> 'register_category'          as register_category,
    postings.posting_metadata ->> 'tender'                     as tender,
    postings.posting_metadata ->> 'counter'                    as counter

from postings
inner join transactions
    on postings.transaction_id = transactions.transaction_id
inner join accounts
    on postings.account_name = accounts.account_name
