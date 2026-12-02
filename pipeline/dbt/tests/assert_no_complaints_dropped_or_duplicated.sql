-- Cleaning must keep every complaint exactly once: the fact table has the same number of
-- rows as the raw table. Returns one row describing the mismatch (no rows = pass).
select raw_rows, fact_rows
from (select count(*) as raw_rows from {{ source('raw', 'raw_complaints') }}),
     (select count(*) as fact_rows from {{ ref('fct_complaints') }})
where raw_rows <> fact_rows
