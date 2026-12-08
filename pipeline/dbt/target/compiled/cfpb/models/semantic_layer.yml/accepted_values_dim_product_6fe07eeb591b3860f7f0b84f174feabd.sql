
    
    

with all_values as (

    select
        product as value_field,
        count(*) as n_records

    from "cfpb"."main"."dim_product"
    group by product

)

select *
from all_values
where value_field not in (
    'Credit reporting or other personal consumer reports','Debt collection','Credit card','Checking or savings account','Mortgage','Money transfer, virtual currency, or money service','Student loan','Vehicle loan or lease','Payday loan, title loan, personal loan, or advance loan','Prepaid card','Debt or credit management'
)


