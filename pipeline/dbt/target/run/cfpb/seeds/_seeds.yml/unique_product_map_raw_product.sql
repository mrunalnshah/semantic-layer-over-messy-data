
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

select
    raw_product as unique_field,
    count(*) as n_records

from "cfpb"."main"."product_map"
where raw_product is not null
group by raw_product
having count(*) > 1



  
  
      
    ) dbt_internal_test