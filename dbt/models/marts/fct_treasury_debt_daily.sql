select record_date, tot_pub_debt_out_amt, debt_held_public_amt, intragov_hold_amt,
       tot_pub_debt_out_amt - lag(tot_pub_debt_out_amt) over (order by record_date) as daily_change
from {{ ref('stg_treasury_debt') }}
