select
    cast(ticket_id as varchar)             as ticket_id,
    cast(created_at as timestamp)          as ticket_created_at,
    cast(staff_id as varchar)              as staff_id,
    cast(customer_id as varchar)           as customer_id,
    cast(ticket_type as varchar)           as ticket_type,
    cast(refund_of_ticket_id as varchar)   as refund_of_ticket_id,
    cast(payment_method as varchar)        as payment_method,
    cast(card_token as varchar)            as card_token,
    cast(gift_card_id as varchar)          as gift_card_id,
    cast(subtotal as decimal(10, 2))       as subtotal_amount,
    cast(tax as decimal(10, 2))            as tax_amount,
    cast(total as decimal(10, 2))          as total_amount
from {{ source('pos', 'pos_tickets') }}
