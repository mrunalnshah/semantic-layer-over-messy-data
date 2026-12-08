
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

select
    "Complaint ID" as unique_field,
    count(*) as n_records

from "cfpb"."main"."raw_complaints"
where "Complaint ID" is not null
group by "Complaint ID"
having count(*) > 1



  
  
      
    ) dbt_internal_test