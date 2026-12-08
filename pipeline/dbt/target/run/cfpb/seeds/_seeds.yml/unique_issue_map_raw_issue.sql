
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

select
    raw_issue as unique_field,
    count(*) as n_records

from "cfpb"."main"."issue_map"
where raw_issue is not null
group by raw_issue
having count(*) > 1



  
  
      
    ) dbt_internal_test