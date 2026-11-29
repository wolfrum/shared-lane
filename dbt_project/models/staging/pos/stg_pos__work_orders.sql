select
    cast(work_order_id as varchar)         as work_order_id,
    cast(customer_id as varchar)           as customer_id,
    cast(bike_id as varchar)               as bike_id,
    cast(service_type as varchar)          as service_type,
    cast(dropped_off_at as timestamp)      as dropped_off_at,
    cast(completed_at as timestamp)        as completed_at,
    cast(picked_up_at as timestamp)        as picked_up_at,
    cast(labor_hours as decimal(5, 2))     as labor_hours,
    cast(mechanic_staff_id as varchar)     as mechanic_staff_id,
    cast(pickup_ticket_id as varchar)      as pickup_ticket_id
from {{ source('pos', 'work_orders') }}
