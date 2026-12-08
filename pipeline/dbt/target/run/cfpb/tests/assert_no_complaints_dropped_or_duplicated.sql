
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  -- Cleaning must keep every complaint exactly once: the fact table has the same number of
-- rows as the raw table. Returns one row describing the mismatch (no rows = pass).
select raw_rows, fact_rows
from (select count(*) as raw_rows from "cfpb"."main"."raw_complaints"),
     (select count(*) as fact_rows from "cfpb"."main"."fct_complaints")
where raw_rows <> fact_rows
  
  
      
    ) dbt_internal_test