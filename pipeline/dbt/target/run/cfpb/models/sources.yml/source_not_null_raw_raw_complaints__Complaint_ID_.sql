
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select "Complaint ID"
from "cfpb"."main"."raw_complaints"
where "Complaint ID" is null



  
  
      
    ) dbt_internal_test