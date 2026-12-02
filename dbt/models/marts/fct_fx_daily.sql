-- USD per one unit of each currency, derived from ECB EUR-based reference rates (information only, not for trading).
with usd as (
    select rate_date, rate as usd_rate from {{ ref('stg_ecb_fx_rates') }} where currency = 'USD'
),
all_rates as (
    select rate_date, currency, rate from {{ ref('stg_ecb_fx_rates') }}
    union all
    select rate_date, 'EUR', 1.0 from usd
)
select r.rate_date, r.currency, r.rate as per_eur, u.usd_rate / r.rate as usd_per_unit
from all_rates r
join usd u using (rate_date)
