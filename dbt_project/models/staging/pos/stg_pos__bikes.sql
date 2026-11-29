select
    cast(bike_id as varchar)       as bike_id,
    cast(customer_id as varchar)   as customer_id,
    cast(bike_type as varchar)     as bike_type,
    cast(model_year as integer)    as model_year,
    cast(added_at as timestamp)    as added_at
from {{ source('pos', 'bikes') }}
