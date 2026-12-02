-- Annual company financials in USD, one row per company and fiscal period end.
-- Flow facts use periods of roughly one year; balance sheet facts are instants (period_start sentinel).
with facts as (
    select cik, tag, period_end, val, filed,
           case when period_start = date '1900-01-01' then 'instant'
                when period_end - period_start between 350 and 380 then 'annual'
                else 'other' end as kind
    from {{ ref('stg_sec_facts') }}
    where unit = 'USD'
)
select c.cik, c.ticker, c.name, f.period_end,
       max(case when f.tag = 'Revenues' then f.val end) as revenues_tag,
       coalesce(
           max(case when f.tag = 'Revenues' then f.val end),
           max(case when f.tag = 'RevenueFromContractWithCustomerExcludingAssessedTax' then f.val end),
           max(case when f.tag = 'SalesRevenueNet' then f.val end)
       ) as revenue_usd,
       max(case when f.tag = 'NetIncomeLoss' then f.val end) as net_income_usd,
       max(case when f.tag = 'OperatingIncomeLoss' then f.val end) as operating_income_usd,
       max(case when f.tag = 'Assets' then f.val end) as total_assets_usd,
       max(case when f.tag = 'Liabilities' then f.val end) as total_liabilities_usd,
       max(case when f.tag = 'StockholdersEquity' then f.val end) as equity_usd,
       max(case when f.tag = 'CashAndCashEquivalentsAtCarryingValue' then f.val end) as cash_usd,
       max(f.filed) as last_filed
from facts f
join {{ ref('stg_sec_companies') }} c using (cik)
where f.kind in ('annual', 'instant')
group by c.cik, c.ticker, c.name, f.period_end
