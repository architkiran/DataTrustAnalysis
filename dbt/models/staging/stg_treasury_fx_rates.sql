-- One row per country currency and quarter; amendments (later effective_date) win.
select record_date, country, currency, country_currency_desc, exchange_rate, effective_date
from (
    select *, row_number() over (
        partition by record_date, country_currency_desc order by effective_date desc
    ) as rn
    from {{ source('raw', 'treasury_fx_rates') }}
) x
where rn = 1
