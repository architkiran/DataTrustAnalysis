select rate_date, currency, rate::numeric as rate
from {{ source('raw', 'ecb_fx_rates') }}
where rate is not null
