{{ config(materialized='view') }}
-- s1's table as it is: a view, not a copy.
select * from {{ source('s1', 'dim_location') }}
