
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select issue_id
from "cfpb"."main"."dim_issue"
where issue_id is null



  
  
      
    ) dbt_internal_test