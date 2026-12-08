
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  

select product as unexpected_value, count(*) as n
from "cfpb"."main"."dim_product"
where product is not null
  and product not in (
    'Credit reporting or other personal consumer reports',
    'Debt collection',
    'Credit card',
    'Checking or savings account',
    'Mortgage',
    'Money transfer, virtual currency, or money service',
    'Student loan',
    'Vehicle loan or lease',
    'Payday loan, title loan, personal loan, or advance loan',
    'Prepaid card',
    'Debt or credit management'
  )
group by 1


  
  
      
    ) dbt_internal_test