
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  

select company_public_response as unexpected_value, count(*) as n
from "cfpb"."main"."fct_complaints"
where company_public_response is not null
  and company_public_response not in (
    'Company has responded to the consumer and the CFPB and chooses not to provide a public response',
    'Company believes it acted appropriately as authorized by contract or law',
    'Company chooses not to provide a public response',
    'Company disputes the facts presented in the complaint',
    'Company believes the complaint is the result of a misunderstanding',
    'Company believes complaint caused principally by actions of third party outside the control or direction of the company',
    'Company believes the complaint provided an opportunity to answer consumer''s questions',
    'Company can''t verify or dispute the facts in the complaint',
    'Company believes complaint is the result of an isolated error',
    'Company believes complaint represents an opportunity for improvement to better serve consumers',
    'Company believes complaint relates to a discontinued policy or procedure'
  )
group by 1


  
  
      
    ) dbt_internal_test