{{ config(materialized='ephemeral') }}
-- Each complaint once for every time window it falls in: the six time words of
-- definitions/terms.yaml, then its calendar year ('2024'). Feeds the two ranking tables.
select f.complaint_id, f.company_id, f.product_id, f.severity_tier, w.time_window
from {{ ref('fct_complaints') }} f
cross join lateral (
    select 'last 3 years' as time_window where f.in_last_3_years
    union all select 'last 12 months' where f.in_last_12_months
    union all select 'last year' where f.in_last_year
    union all select 'this year' where f.in_this_year
    union all select 'last month' where f.in_last_month
    union all select 'same period last year' where f.in_same_period_last_year
    union all select cast(year(f.date_received) as varchar)
) w
