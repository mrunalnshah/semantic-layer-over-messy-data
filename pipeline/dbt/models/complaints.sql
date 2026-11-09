-- One row per complaint. Placeholder: an unchanged copy of the raw table.
-- Cleaning rules go here, or in models this one selects from.
select * from {{ source('raw', 'raw_complaints') }}