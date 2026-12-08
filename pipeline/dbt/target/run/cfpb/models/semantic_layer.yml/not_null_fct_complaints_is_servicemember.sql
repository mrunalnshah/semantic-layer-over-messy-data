
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select is_servicemember
from "cfpb"."main"."fct_complaints"
where is_servicemember is null



  
  
      
    ) dbt_internal_test