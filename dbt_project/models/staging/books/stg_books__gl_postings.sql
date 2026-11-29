select
    cast(transaction_id as varchar)        as transaction_id,
    cast(posting_index as integer)         as posting_index,
    cast(account as varchar)               as account_name,
    cast(amount as decimal(18, 2))         as amount,
    cast(currency as varchar)              as currency,
    cast(metadata as json)                 as posting_metadata
from {{ source('books', 'gl_postings') }}
