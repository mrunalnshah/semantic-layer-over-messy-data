-- Each company's share of serious complaints, per time window and product, as
-- definitions/terms.yaml defines the ranking:
--   serious = tier 'high'; worst = highest high_pct first, ties to the higher medium_pct,
--   then more complaints, then the name; safest = the other end (lower medium_pct first);
--   only companies with at least 500 complaints in the window (and the product) are ranked;
--   product NULL = all products; top_product marks the 4 products a ranking uses when the
--   question names none: the most complaints in the window, among products with at least
--   1% serious complaints.
with scoped as (
    select w.time_window, p.product, c.company_name, w.severity_tier
    from {{ ref('complaint_windows') }} w
    join {{ ref('dim_product') }} p using (product_id)
    join {{ ref('dim_company') }} c using (company_id)
    union all
    select w.time_window, null, c.company_name, w.severity_tier
    from {{ ref('complaint_windows') }} w
    join {{ ref('dim_company') }} c using (company_id)
),
shares as (
    select time_window, product, company_name,
        count(*) as complaints,
        100.0 * count(*) filter (where severity_tier = 'high') / count(*) as high_pct,
        100.0 * count(*) filter (where severity_tier = 'medium') / count(*) as medium_pct
    from scoped
    group by time_window, product, company_name
    having count(*) >= 500
),
product_counts as (
    select w.time_window, p.product, count(*) as complaints
    from {{ ref('complaint_windows') }} w
    join {{ ref('dim_product') }} p using (product_id)
    group by w.time_window, p.product
    having 100.0 * count(*) filter (where w.severity_tier = 'high') / count(*) >= 1
),
top_products as (
    select time_window, product
    from product_counts
    qualify row_number() over (partition by time_window order by complaints desc, product) <= 4
)
select
    s.time_window, s.product, s.company_name, s.complaints, s.high_pct, s.medium_pct,
    row_number() over (partition by s.time_window, s.product
                       order by s.high_pct desc, s.medium_pct desc, s.complaints desc, s.company_name) as worst_rank,
    row_number() over (partition by s.time_window, s.product
                       order by s.high_pct, s.medium_pct, s.complaints desc, s.company_name) as safest_rank,
    t.product is not null as top_product
from shares s
left join top_products t on t.time_window = s.time_window and t.product = s.product
