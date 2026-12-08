
    

    create  table
      "cfpb"."main"."dim_location__dbt_tmp"
  
    
    as (
      -- One row per US state or other CFPB location code (territories, military mail),
-- from the us_states seed, with Census regions. Keyed by the two-letter state_code,
-- which fct_complaints stores directly.

select
    state_code,
    state_name,
    location_type,
    region,
    division
from "cfpb"."main"."us_states"
    );
    
  