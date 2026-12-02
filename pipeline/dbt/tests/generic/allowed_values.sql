{#
  Generic test: every non-NULL value of the column is in `values`.

  Like dbt's built-in accepted_values, but it escapes apostrophes, so values such as
  "consumer's questions" work. semantic_layer.yml uses it for every category column,
  and the context builder shows the same list to the LLM, so the values the LLM is told
  about are exactly the values the data is tested to contain.
  Returns each unexpected value with its count (no rows = pass).
#}
{% test allowed_values(model, column_name, values) %}

select {{ column_name }} as unexpected_value, count(*) as n
from {{ model }}
where {{ column_name }} is not null
  and {{ column_name }} not in (
    {%- for value in values %}
    '{{ value | replace("'", "''") }}'{{ "," if not loop.last }}
    {%- endfor %}
  )
group by 1

{% endtest %}
