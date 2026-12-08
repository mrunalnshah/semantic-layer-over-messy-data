
    

    create  table
      "cfpb"."main"."dim_issue__dbt_tmp"
  
    
    as (
      -- One row per (current issue, sub-issue) pair that occurs in the data. Complaints with
-- no issue (6 in the full file) get no row here; their issue_id in fct_complaints is NULL.

with issues as (
    select distinct issue, sub_issue
    from "cfpb"."main"."int_complaints_mapped"
    where issue is not null
)

select
    row_number() over (order by issue, sub_issue nulls first)::integer as issue_id,
    issue,
    sub_issue
from issues
    );
    
  