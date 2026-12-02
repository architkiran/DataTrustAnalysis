CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;
CREATE SCHEMA IF NOT EXISTS dq;
CREATE SCHEMA IF NOT EXISTS sandbox;

-- Untouched API responses (small payloads) plus metadata for all pulls.
CREATE TABLE IF NOT EXISTS raw.api_responses (
    id           BIGSERIAL PRIMARY KEY,
    source       TEXT NOT NULL,
    endpoint     TEXT NOT NULL,
    params       JSONB,
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    http_status  INT,
    body_sha256  TEXT,
    body_bytes   BIGINT,
    payload      JSONB          -- null when the body is larger than the storage cap
);

CREATE TABLE IF NOT EXISTS raw.ecb_fx_rates (
    rate_date  DATE NOT NULL,
    currency   TEXT NOT NULL,
    rate       NUMERIC,
    loaded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (rate_date, currency)
);

CREATE TABLE IF NOT EXISTS raw.treasury_debt_to_penny (
    record_date            DATE PRIMARY KEY,
    debt_held_public_amt   NUMERIC,
    intragov_hold_amt      NUMERIC,
    tot_pub_debt_out_amt   NUMERIC,
    loaded_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.treasury_fx_rates (
    record_date            DATE NOT NULL,
    country                TEXT,
    currency               TEXT,
    country_currency_desc  TEXT NOT NULL,
    exchange_rate          NUMERIC,
    effective_date         DATE NOT NULL,
    loaded_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (record_date, country_currency_desc, effective_date)
);

CREATE TABLE IF NOT EXISTS raw.sec_companies (
    cik        TEXT PRIMARY KEY,
    ticker     TEXT NOT NULL,
    name       TEXT,
    loaded_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.sec_filings (
    cik               TEXT NOT NULL,
    accession_number  TEXT NOT NULL,
    form              TEXT,
    filing_date       DATE,
    report_date       DATE,
    primary_document  TEXT,
    loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (cik, accession_number)
);

-- period_start uses the sentinel 1900-01-01 for instant (balance sheet) concepts.
CREATE TABLE IF NOT EXISTS raw.sec_company_facts (
    cik           TEXT NOT NULL,
    taxonomy      TEXT NOT NULL,
    tag           TEXT NOT NULL,
    unit          TEXT NOT NULL,
    period_start  DATE NOT NULL DEFAULT '1900-01-01',
    period_end    DATE NOT NULL,
    val           NUMERIC,
    accn          TEXT NOT NULL,
    fy            INT,
    fp            TEXT,
    form          TEXT,
    filed         DATE,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (cik, taxonomy, tag, unit, period_start, period_end, accn)
);
