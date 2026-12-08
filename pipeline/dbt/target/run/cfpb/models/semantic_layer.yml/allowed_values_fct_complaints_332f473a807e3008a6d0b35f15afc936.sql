
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  

select company_response as unexpected_value, count(*) as n
from "cfpb"."main"."fct_complaints"
where company_response is not null
  and company_response not in (
    'Closed with explanation',
    'Closed with non-monetary relief',
    'Closed with monetary relief',
    'In progress',
    'Untimely response',
    'Closed without relief',
    'Closed',
    'Closed with relief'
  )
group by 1


  
  
      
    ) dbt_internal_test