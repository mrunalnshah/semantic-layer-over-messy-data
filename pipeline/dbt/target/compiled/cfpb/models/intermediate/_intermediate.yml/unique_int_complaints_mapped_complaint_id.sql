
    
    

select
    complaint_id as unique_field,
    count(*) as n_records

from "cfpb"."main"."int_complaints_mapped"
where complaint_id is not null
group by complaint_id
having count(*) > 1


