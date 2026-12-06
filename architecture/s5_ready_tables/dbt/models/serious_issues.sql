-- The serious (tier 'high') Issue and Sub-issue pairs, as filed, per time window and
-- product (NULL = all products), the most often filed first: "the most serious complaints"
-- in definitions/terms.yaml.
with serious as (
    select w.time_window, p.product, m.issue_raw as issue, m.sub_issue
    from {{ ref('complaint_windows') }} w
    join {{ source('s1', 'int_complaints_mapped') }} m using (complaint_id)
    join {{ ref('dim_product') }} p on p.product_id = w.product_id
    where w.severity_tier = 'high'
),
counted as (
    select time_window, product, issue, sub_issue, count(*) as complaints
    from (
        select time_window, product, issue, sub_issue from serious
        union all
        select time_window, null, issue, sub_issue from serious
    )
    group by time_window, product, issue, sub_issue
)
select *, row_number() over (partition by time_window, product
                             order by complaints desc, issue, sub_issue) as rank
from counted
