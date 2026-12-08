
    
    

select
    raw_issue as unique_field,
    count(*) as n_records

from "cfpb"."main"."issue_map"
where raw_issue is not null
group by raw_issue
having count(*) > 1


