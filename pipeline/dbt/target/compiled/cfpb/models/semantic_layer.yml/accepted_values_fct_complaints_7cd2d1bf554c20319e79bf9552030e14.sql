
    
    

with all_values as (

    select
        company_response as value_field,
        count(*) as n_records

    from "cfpb"."main"."fct_complaints"
    group by company_response

)

select *
from all_values
where value_field not in (
    'Closed with explanation','Closed with non-monetary relief','Closed with monetary relief','In progress','Untimely response','Closed without relief','Closed','Closed with relief'
)


