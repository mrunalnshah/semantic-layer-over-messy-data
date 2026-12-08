
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

with all_values as (

    select
        submitted_via as value_field,
        count(*) as n_records

    from "cfpb"."main"."fct_complaints"
    group by submitted_via

)

select *
from all_values
where value_field not in (
    'Web','Referral','Phone','Postal mail','Fax','Email'
)



  
  
      
    ) dbt_internal_test