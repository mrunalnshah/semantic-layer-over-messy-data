

select region as unexpected_value, count(*) as n
from "cfpb"."main"."dim_location"
where region is not null
  and region not in (
    'Northeast',
    'Midwest',
    'South',
    'West',
    'Territories',
    'Military'
  )
group by 1

