
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  

select region as unexpected_value, count(*) as n
from "cfpb"."main"."dim_location"
where region is not null
  and region not in (
    'Northeast',
    'Midwest',
    'South',
    'West',
    'Territories',
    'Military'
  )
group by 1


  
  
      
    ) dbt_internal_test