select
    cast(customer_id as varchar)   as customer_id,
    cast(first_name as varchar)    as first_name,
    cast(last_name as varchar)     as last_name,
    cast(created_at as timestamp)  as account_created_at
from {{ source('pos', 'customers') }}
