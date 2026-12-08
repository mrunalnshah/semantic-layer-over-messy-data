
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select product_raw
from "cfpb"."main"."stg_complaints"
where product_raw is null



  
  
      
    ) dbt_internal_test