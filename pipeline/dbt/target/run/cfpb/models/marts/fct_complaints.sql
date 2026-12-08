
    

    create  table
      "cfpb"."main"."fct_complaints__dbt_tmp"
  
    
    as (
      -- The fact table: one row per complaint, with foreign keys to the four dimensions and
-- every measure and flag the metrics in semantic_layer.yml are computed from.
-- Category text lives in the dimensions, so each name is stored (and fixed) once.

with complaints as (
    select * from "cfpb"."main"."int_complaints_mapped"
)

select
    c.complaint_id,
    c.date_received,
    c.date_sent_to_company,
    c.days_to_company,
    co.company_id,
    p.product_id,
    i.issue_id,
    c.state_code,
    c.zip_code,
    c.zip3,
    c.submitted_via,
    c.company_response,
    c.company_public_response,
    c.timely_response,
    c.is_servicemember,
    c.is_older_american
from complaints c
join "cfpb"."main"."dim_company" co
    on co.company_name = c.company_name
join "cfpb"."main"."dim_product" p
    on  p.product = c.product
    and p.sub_product is not distinct from c.sub_product
left join "cfpb"."main"."dim_issue" i
    on  i.issue = c.issue
    and i.sub_issue is not distinct from c.sub_issue
    );
    
  