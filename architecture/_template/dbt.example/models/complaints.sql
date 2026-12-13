-- One example model: one row per complaint with clean names and real types.
-- Replace it with your own models. Each becomes a table in your schema.
select
    cast("Complaint ID" as bigint)               as complaint_id,
    try_cast("Date received" as date)            as date_received,
    "Product"                                    as product,
    "Company"                                    as company,
    "State"                                      as state,
    "Timely response?" = 'Yes'                   as timely_response
from {{ source('raw', 'raw_complaints') }}
