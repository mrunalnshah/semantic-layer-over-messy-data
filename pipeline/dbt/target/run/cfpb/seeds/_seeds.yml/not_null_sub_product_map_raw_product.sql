
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select raw_product
from "cfpb"."main"."sub_product_map"
where raw_product is null



  
  
      
    ) dbt_internal_test