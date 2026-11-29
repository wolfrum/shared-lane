-- One row per shop account.
with

customers as (
    select * from {{ ref('stg_pos__customers') }}
),

bikes as (
    select customer_id, count(*) as bikes_on_file
    from {{ ref('stg_pos__bikes') }}
    group by customer_id
),

saved_cards as (
    select customer_id, count(*) as saved_cards
    from {{ ref('stg_pos__card_tokens') }}
    where customer_id is not null
    group by customer_id
)

select
    customers.customer_id,
    customers.first_name,
    customers.last_name,
    customers.account_created_at,
    coalesce(bikes.bikes_on_file, 0)       as bikes_on_file,
    coalesce(saved_cards.saved_cards, 0)   as saved_cards
from customers
left join bikes
    on customers.customer_id = bikes.customer_id
left join saved_cards
    on customers.customer_id = saved_cards.customer_id
