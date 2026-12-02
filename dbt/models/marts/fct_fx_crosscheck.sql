-- Treasury quarter-end rates (foreign units per USD) against the rate implied by ECB cross rates.
with t as (
    select f.record_date, f.country, f.currency, f.exchange_rate, m.ecb_currency
    from {{ ref('stg_treasury_fx_rates') }} f
    join {{ ref('treasury_ecb_currency_map') }} m on m.country = f.country
),
ref_dates as (
    select distinct t.record_date,
           (select max(e.rate_date) from {{ ref('stg_ecb_fx_rates') }} e where e.rate_date <= t.record_date) as ecb_date
    from t
)
select t.record_date, d.ecb_date, t.country, t.ecb_currency, t.exchange_rate as treasury_rate,
       c.rate / u.rate as implied_rate,
       abs(t.exchange_rate / (c.rate / u.rate) - 1) as abs_diff_ratio
from t
join ref_dates d on d.record_date = t.record_date
join {{ ref('stg_ecb_fx_rates') }} u on u.rate_date = d.ecb_date and u.currency = 'USD'
join (
    select rate_date, currency, rate from {{ ref('stg_ecb_fx_rates') }}
    union all
    select rate_date, 'EUR', 1.0 from {{ ref('stg_ecb_fx_rates') }} where currency = 'USD'
) c on c.rate_date = d.ecb_date and c.currency = t.ecb_currency
