
    
    

select
    "Complaint ID" as unique_field,
    count(*) as n_records

from "cfpb"."main"."raw_complaints"
where "Complaint ID" is not null
group by "Complaint ID"
having count(*) > 1


