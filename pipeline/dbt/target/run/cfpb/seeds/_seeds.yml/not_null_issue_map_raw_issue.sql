
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select raw_issue
from "cfpb"."main"."issue_map"
where raw_issue is null



  
  
      
    ) dbt_internal_test