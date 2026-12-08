
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select product
from "cfpb"."main"."int_complaints_mapped"
where product is null



  
  
      
    ) dbt_internal_test