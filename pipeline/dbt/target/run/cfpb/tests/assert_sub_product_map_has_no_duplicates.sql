
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  -- A raw (product, sub-product) pair may appear only once in sub_product_map; otherwise
-- the mapping join would duplicate complaints. Returns the offending pairs (none = pass).
select raw_product, raw_sub_product, count(*) as n
from "cfpb"."main"."sub_product_map"
group by raw_product, raw_sub_product
having count(*) > 1
  
  
      
    ) dbt_internal_test