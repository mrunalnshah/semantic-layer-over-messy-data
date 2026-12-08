
  
  create view "cfpb"."main"."int_complaints_mapped__dbt_tmp" as (
    -- Maps old category names to CFPB's current (2023+) ones, so a question about a product
-- or issue covers every year of data, not only the years since its latest rename.
--
-- Product and sub-product: the most specific rule wins.
--   1. sub_product_map: an exact (raw product, raw sub-product) match, which may move a
--      sub-product to a different product (Consumer Loan / Vehicle loan -> Vehicle loan
--      or lease / Loan). An empty raw_sub_product matches complaints with no sub-product.
--   2. product_map: a product-level rename; the sub-product name is kept.
--   3. No match: the name is already current and is kept as is.
-- Issue: issue_map renames old issues with a clear current equivalent; others are kept.
--
-- The raw names stay alongside (_raw columns) so every mapping can be audited.

with complaints as (

    select * from "cfpb"."main"."stg_complaints"

)

select
    c.*,
    coalesce(sp.product, pm.product, c.product_raw)         as product,
    coalesce(sp.sub_product, c.sub_product_raw)             as sub_product,
    coalesce(im.issue, c.issue_raw)                         as issue,
    (sp.product is not null or pm.product is not null)      as product_was_mapped,
    (im.issue is not null)                                  as issue_was_mapped
from complaints c
left join "cfpb"."main"."sub_product_map" sp
    on  sp.raw_product = c.product_raw
    and sp.raw_sub_product is not distinct from c.sub_product_raw
left join "cfpb"."main"."product_map" pm
    on  pm.raw_product = c.product_raw
left join "cfpb"."main"."issue_map" im
    on  im.raw_issue = c.issue_raw
  );
