-- s1's complaints, plus what the vague words need, so the SQL needs no extra join:
--   severity_tier, severity_rule: from definitions.issue_severity, joined on the Issue and
--     Sub-issue as filed (s1's dim_issue holds today's names, which the table isn't keyed by);
--   in_<window>: one yes/no column per time word in definitions/terms.yaml, counted from
--     the data's last day, never from today.
with last_day as (
    select max(date_received) as d from {{ source('s1', 'fct_complaints') }}
)
select
    f.*,
    s.tier as severity_tier,
    s.rule as severity_rule,
    f.date_received > last_day.d - interval 3 year                                   as in_last_3_years,
    f.date_received > last_day.d - interval 12 month                                 as in_last_12_months,
    year(f.date_received) = year(last_day.d) - 1                                     as in_last_year,
    year(f.date_received) = year(last_day.d)                                         as in_this_year,
    f.date_received >= date_trunc('month', last_day.d) - interval 1 month
        and f.date_received < date_trunc('month', last_day.d)                        as in_last_month,
    year(f.date_received) = year(last_day.d) - 1
        and f.date_received <= last_day.d - interval 1 year                          as in_same_period_last_year
from {{ source('s1', 'fct_complaints') }} f
join {{ source('s1', 'int_complaints_mapped') }} m using (complaint_id)
cross join last_day
left join {{ source('definitions', 'issue_severity') }} s
    on s.issue is not distinct from m.issue_raw
   and s.sub_issue is not distinct from m.sub_issue
