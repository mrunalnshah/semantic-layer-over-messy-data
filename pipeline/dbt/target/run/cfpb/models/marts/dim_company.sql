
    

    create  table
      "cfpb"."main"."dim_company__dbt_tmp"
  
    
    as (
      -- One row per company that received at least one complaint.
-- company_id is a surrogate key: the company's position in name order, so it is stable
-- for a given dataset and readable in query results.

with companies as (
    select distinct company_name
    from "cfpb"."main"."int_complaints_mapped"
)

select
    row_number() over (order by company_name)::integer          as company_id,
    company_name,
    -- The three nationwide credit reporting agencies ("credit bureaus") receive ~80% of
    -- all complaints, so questions often single them out.
    company_name in (
        'EQUIFAX, INC.',
        'Experian Information Solutions Inc.',
        'TRANSUNION INTERMEDIATE HOLDINGS, INC.'
    )                                                            as is_credit_bureau
from companies
    );
    
  