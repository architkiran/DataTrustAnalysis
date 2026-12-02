-- Latest reported value per company, tag and period (restatements replace earlier values).
select cik, tag, unit, period_start, period_end, val, accn, fy, fp, form, filed
from (
    select *, row_number() over (
        partition by cik, taxonomy, tag, unit, period_start, period_end order by filed desc, accn desc
    ) as rn
    from {{ source('raw', 'sec_company_facts') }}
) x
where rn = 1
