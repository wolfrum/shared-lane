select
    cast(account as varchar)       as account_name,
    cast(account_type as varchar)  as account_type,
    cast(business as varchar)      as business,
    cast(open_date as date)        as opened_on,
    cast(close_date as date)       as closed_on,
    cast(currencies as varchar)    as currencies,
    cast(metadata as json)         as account_metadata
from {{ source('books', 'gl_accounts') }}
