select
    cast(service_plan_id as varchar)           as service_plan_id,
    cast(customer_id as varchar)               as customer_id,
    cast(bike_id as varchar)                   as bike_id,
    cast(purchase_ticket_line_id as varchar)   as purchase_ticket_line_id,
    cast(purchased_at as timestamp)            as purchased_at,
    cast(starts_on as date)                    as starts_on,
    cast(ends_on as date)                      as ends_on,
    cast(price as decimal(10, 2))              as price
from {{ source('pos', 'service_plans') }}
