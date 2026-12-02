select cik, ticker, name from {{ source('raw', 'sec_companies') }}
