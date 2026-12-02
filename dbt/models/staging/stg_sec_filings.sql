select cik, accession_number, form, filing_date, report_date, primary_document
from {{ source('raw', 'sec_filings') }}
