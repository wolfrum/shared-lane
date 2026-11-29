-- One row per register ticket line, with its ticket's context.
with

lines as (
    select * from {{ ref('stg_pos__ticket_lines') }}
),

tickets as (
    select * from {{ ref('stg_pos__tickets') }}
)

select
    lines.ticket_line_id,
    lines.ticket_id,
    lines.line_number,
    tickets.ticket_created_at,
    cast(tickets.ticket_created_at as date)        as ticket_date,
    tickets.ticket_type,
    tickets.ticket_type = 'refund'                 as is_refund,
    tickets.staff_id,
    tickets.customer_id,
    tickets.payment_method,
    lines.sku,
    lines.item_name,
    lines.register_category,
    lines.business,
    lines.quantity,
    lines.unit_price,
    lines.line_amount,
    lines.is_taxable,
    lines.tax_amount,

    -- Gross sales rule: the pre-tax amount of lines on sale tickets.
    -- Refund tickets contribute zero (they are tracked separately).
    case
        when tickets.ticket_type = 'sale' then lines.line_amount
        else cast(0 as decimal(10, 2))
    end                                            as gross_sales_amount,

    lines.work_order_id,
    lines.service_plan_id,
    lines.gift_card_id

from lines
inner join tickets
    on lines.ticket_id = tickets.ticket_id
