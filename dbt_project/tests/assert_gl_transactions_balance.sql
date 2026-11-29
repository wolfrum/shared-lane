-- Double-entry check: every journal entry's postings must sum to zero in each
-- currency. Returns the entries that don't; the test fails if any are returned.
select
    transaction_id,
    currency,
    sum(amount) as imbalance
from {{ ref('fct_gl_postings') }}
group by transaction_id, currency
having sum(amount) <> 0
