
    
    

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


