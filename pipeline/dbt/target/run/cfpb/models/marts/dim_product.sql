
    

    create  table
      "cfpb"."main"."dim_product__dbt_tmp"
  
    
    as (
      -- One row per (current product, current sub-product) pair that occurs in the data.
-- Names are CFPB's current categories; see int_complaints_mapped for the renames.

with products as (
    select distinct product, sub_product
    from "cfpb"."main"."int_complaints_mapped"
)

select
    row_number() over (order by product, sub_product nulls first)::integer as product_id,
    product,
    sub_product
from products
    );
    
  