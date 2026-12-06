-- s5's complaints are s1's, one row each: the severity join adds or drops none.
select 'row counts differ' as problem
where (select count(*) from {{ ref('fct_complaints') }})
   <> (select count(*) from {{ source('s1', 'fct_complaints') }})
