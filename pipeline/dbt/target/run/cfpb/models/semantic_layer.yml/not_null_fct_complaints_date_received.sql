
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select date_received
from "cfpb"."main"."fct_complaints"
where date_received is null



  
  
      
    ) dbt_internal_test