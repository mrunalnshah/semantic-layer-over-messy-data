
    
    

select
    issue_id as unique_field,
    count(*) as n_records

from "cfpb"."main"."dim_issue"
where issue_id is not null
group by issue_id
having count(*) > 1


