
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select is_credit_bureau
from "cfpb"."main"."dim_company"
where is_credit_bureau is null



  
  
      
    ) dbt_internal_test