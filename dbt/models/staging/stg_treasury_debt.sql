select record_date, debt_held_public_amt, intragov_hold_amt, tot_pub_debt_out_amt
from {{ source('raw', 'treasury_debt_to_penny') }}
