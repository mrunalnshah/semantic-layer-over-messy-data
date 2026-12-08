
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

with all_values as (

    select
        company_public_response as value_field,
        count(*) as n_records

    from "cfpb"."main"."fct_complaints"
    group by company_public_response

)

select *
from all_values
where value_field not in (
    'Company has responded to the consumer and the CFPB and chooses not to provide a public response','Company believes it acted appropriately as authorized by contract or law','Company chooses not to provide a public response','Company disputes the facts presented in the complaint','Company believes the complaint is the result of a misunderstanding','Company believes complaint caused principally by actions of third party outside the control or direction of the company','Company believes the complaint provided an opportunity to answer consumer's questions','Company can't verify or dispute the facts in the complaint','Company believes complaint is the result of an isolated error','Company believes complaint represents an opportunity for improvement to better serve consumers','Company believes complaint relates to a discontinued policy or procedure'
)



  
  
      
    ) dbt_internal_test