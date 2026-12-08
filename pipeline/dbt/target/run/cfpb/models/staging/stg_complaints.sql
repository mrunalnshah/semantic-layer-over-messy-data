
  
  create view "cfpb"."main"."stg_complaints__dbt_tmp" as (
    -- Staging: one row per raw complaint, with clean names and real types.
--
-- No rows are added, dropped or merged here, and no categories are renamed (that is
-- int_complaints_mapped). Each numbered rule fixes one problem found by profiling the
-- full CFPB file (19.6M rows, snapshot 2026-12-01); the counts are from that profile.

with source as (

    select * from "cfpb"."main"."raw_complaints"

),

cleaned as (

    select
        -- R1. Complaint ID is a number stored as text; it is unique (0 duplicates).
        cast(trim("Complaint ID") as bigint)                       as complaint_id,

        -- R2. Dates are ISO text ('2024-01-05'). try_cast turns a malformed date into
        --     NULL instead of failing the whole build.
        try_cast(trim("Date received") as date)                    as date_received,
        try_cast(trim("Date sent to company") as date)             as date_sent_to_company,

        -- R3. Text categories: trim stray spaces, and treat empty strings as missing.
        --     Product, sub-product and issue keep their raw names here (suffix _raw);
        --     int_complaints_mapped renames them.
        nullif(trim("Product"), '')                                as product_raw,
        nullif(trim("Sub-product"), '')                            as sub_product_raw,
        nullif(trim("Issue"), '')                                  as issue_raw,
        nullif(trim("Sub-issue"), '')                              as sub_issue,

        -- R4. Company names: 24 names have leading/trailing or doubled spaces, which
        --     would split one company into two. Trim and collapse inner whitespace.
        regexp_replace(trim("Company"), '\s+', ' ', 'g')           as company_name,

        -- R5. State: two-letter codes, except 1,653 rows spelling out
        --     'UNITED STATES MINOR OUTLYING ISLANDS'; that becomes its code 'UM'.
        --     64k rows have no state (NULL).
        case
            when upper(trim("State")) = 'UNITED STATES MINOR OUTLYING ISLANDS' then 'UM'
            else nullif(upper(trim("State")), '')
        end                                                        as state_code,

        -- R6. ZIP code: 93.5% are 5 digits; 5.8% are masked by CFPB for privacy as
        --     3 digits + 'XX' ('021XX'); 139k are fully masked 'XXXXX'; a few hundred
        --     are malformed ('2011-'). zip_code keeps only real 5-digit ZIPs; zip3
        --     keeps the 3-digit prefix whenever it is known (full or partly masked).
        case when regexp_full_match(trim("ZIP code"), '[0-9]{5}')
             then trim("ZIP code") end                             as zip_code,
        case when regexp_full_match(trim("ZIP code"), '[0-9]{5}|[0-9]{3}XX')
             then left(trim("ZIP code"), 3) end                    as zip3,

        -- R7. 'Timely response?' is 'Yes'/'No' text -> boolean.
        case trim("Timely response?")
            when 'Yes' then true
            when 'No'  then false
        end                                                        as timely_response,

        -- R8. Tags is a comma-separated list of up to two labels ('Older American,
        --     Servicemember'), NULL for 96% of rows -> two booleans, false when absent.
        coalesce(contains("Tags", 'Servicemember'), false)         as is_servicemember,
        coalesce(contains("Tags", 'Older American'), false)        as is_older_american,

        nullif(trim("Submitted via"), '')                          as submitted_via,
        nullif(trim("Company response to consumer"), '')           as company_response,

        -- R9. Company public response is NULL for 45% of rows: the company gave no
        --     public statement (the option didn't exist before 2015). Kept as NULL.
        nullif(trim("Company public response"), '')                as company_public_response

    from source

)

select
    *,
    -- R10. Days from CFPB receiving the complaint to forwarding it to the company.
    --      7,050 rows (0.04%) are "sent" before they were received, a data-entry
    --      error; their duration is NULL rather than negative.
    case
        when date_sent_to_company >= date_received
        then date_diff('day', date_received, date_sent_to_company)
    end                                                            as days_to_company
from cleaned
  );
