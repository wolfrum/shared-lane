select
    cast(shift_id as varchar)              as shift_id,
    cast(staff_id as varchar)              as staff_id,
    cast(role as varchar)                  as staff_role,
    cast(counter as varchar)               as counter,
    cast(shift_start as timestamp)         as shift_start_at,
    cast(shift_end as timestamp)           as shift_end_at,
    cast(hourly_rate as decimal(10, 2))    as hourly_rate
from {{ source('pos', 'staff_shifts') }}
