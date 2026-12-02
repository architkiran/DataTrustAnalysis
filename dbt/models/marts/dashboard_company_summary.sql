{{ config(materialized='view') }}
-- Dashboard facing view: latest annual period per company with simple ratios.
with ranked as (
    select *, row_number() over (partition by cik order by period_end desc) as rn
    from {{ ref('fct_company_financials_usd') }}
    where revenue_usd is not null
)
select ticker, name, period_end, revenue_usd, net_income_usd, total_assets_usd,
       case when revenue_usd > 0 then net_income_usd / revenue_usd end as net_margin
from ranked
where rn = 1
