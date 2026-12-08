
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

with all_values as (

    select
        location_type as value_field,
        count(*) as n_records

    from "cfpb"."main"."dim_location"
    group by location_type

)

select *
from all_values
where value_field not in (
    'State','Federal district','Territory','Freely associated state','Military mail'
)



  
  
      
    ) dbt_internal_test