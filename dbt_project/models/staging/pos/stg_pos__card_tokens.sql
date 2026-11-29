select
    cast(card_token as varchar)    as card_token,
    cast(customer_id as varchar)   as customer_id,
    cast(linked_at as timestamp)   as linked_at
from {{ source('pos', 'card_tokens') }}
