
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  

select submitted_via as unexpected_value, count(*) as n
from "cfpb"."main"."fct_complaints"
where submitted_via is not null
  and submitted_via not in (
    'Web',
    'Referral',
    'Phone',
    'Postal mail',
    'Fax',
    'Email'
  )
group by 1


  
  
      
    ) dbt_internal_test