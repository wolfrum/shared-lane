select
    cast(ticket_line_id as varchar)        as ticket_line_id,
    cast(ticket_id as varchar)             as ticket_id,
    cast(line_number as integer)           as line_number,
    cast(sku as varchar)                   as sku,
    cast(item_name as varchar)             as item_name,
    cast(register_category as varchar)     as register_category,
    cast(business as varchar)              as business,
    cast(quantity as integer)              as quantity,
    cast(unit_price as decimal(10, 2))     as unit_price,
    cast(line_amount as decimal(10, 2))    as line_amount,
    cast(taxable as boolean)               as is_taxable,
    cast(tax_amount as decimal(10, 2))     as tax_amount,
    cast(work_order_id as varchar)         as work_order_id,
    cast(service_plan_id as varchar)       as service_plan_id,
    cast(gift_card_id as varchar)          as gift_card_id
from {{ source('pos', 'pos_ticket_lines') }}
