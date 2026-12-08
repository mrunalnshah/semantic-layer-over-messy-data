

select submitted_via as unexpected_value, count(*) as n
from "cfpb"."main"."fct_complaints"
where submitted_via is not null
  and submitted_via not in (
    'Web',
    'Referral',
    'Phone',
    'Postal mail',
    'Fax',
    'Email'
  )
group by 1

