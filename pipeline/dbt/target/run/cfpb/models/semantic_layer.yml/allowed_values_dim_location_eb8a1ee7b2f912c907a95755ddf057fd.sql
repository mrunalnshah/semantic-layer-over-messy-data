
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  

select location_type as unexpected_value, count(*) as n
from "cfpb"."main"."dim_location"
where location_type is not null
  and location_type not in (
    'State',
    'Federal district',
    'Territory',
    'Freely associated state',
    'Military mail'
  )
group by 1


  
  
      
    ) dbt_internal_test