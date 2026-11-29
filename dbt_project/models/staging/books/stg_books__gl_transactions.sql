select
    cast(transaction_id as varchar)    as transaction_id,
    cast("date" as date)               as transaction_date,
    cast(flag as varchar)              as flag,
    cast(payee as varchar)             as payee,
    cast(narration as varchar)         as narration,
    cast(source as varchar)            as source,
    cast(metadata as json)             as transaction_metadata
from {{ source('books', 'gl_transactions') }}
