
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select timely_response
from "cfpb"."main"."stg_complaints"
where timely_response is null



  
  
      
    ) dbt_internal_test