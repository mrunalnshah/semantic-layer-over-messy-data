
  
  create view "cfpb"."main"."complaints__dbt_tmp" as (
    -- One row per complaint. Placeholder: an unchanged copy of the raw table.
-- Cleaning rules go here, or in models this one selects from.
select * from "cfpb"."main"."raw_complaints"
  );
