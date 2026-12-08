
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select product
from "cfpb"."main"."sub_product_map"
where product is null



  
  
      
    ) dbt_internal_test