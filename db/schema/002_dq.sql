CREATE TABLE IF NOT EXISTS dq.ingestion_log (
    id           BIGSERIAL PRIMARY KEY,
    source       TEXT NOT NULL,
    endpoint     TEXT NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL,
    finished_at  TIMESTAMPTZ,
    status       TEXT NOT NULL,          -- success | error
    http_status  INT,
    rows         INT,
    rows_new     INT,
    latency_ms   INT,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS ingestion_log_source_idx ON dq.ingestion_log (source, started_at DESC);

-- Data contract per table.
CREATE TABLE IF NOT EXISTS dq.table_owners (
    schema_name       TEXT NOT NULL DEFAULT 'raw',
    table_name        TEXT NOT NULL,
    owner             TEXT NOT NULL,
    source            TEXT,
    schedule_type     TEXT NOT NULL,     -- ecb_target | us_business_day | quarterly | sec_cadence
    max_lag_days      NUMERIC,           -- extra tolerance beyond the calendar expectation
    time_column       TEXT,
    group_column       TEXT,              -- entity column for per-group volume and drift checks
    min_rows          BIGINT,
    max_rows          BIGINT,
    required_columns  JSONB NOT NULL,    -- {"col": "type"}
    key_columns       JSONB NOT NULL,
    null_columns      JSONB NOT NULL DEFAULT '[]',
    drift_column      TEXT,
    checks            JSONB NOT NULL,    -- list of enabled check names
    PRIMARY KEY (schema_name, table_name)
);

CREATE TABLE IF NOT EXISTS dq.check_results (
    id             BIGSERIAL PRIMARY KEY,
    run_id         TEXT NOT NULL,
    check_name     TEXT NOT NULL,
    schema_name    TEXT NOT NULL DEFAULT 'raw',
    table_name     TEXT NOT NULL,
    run_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    observed_value NUMERIC,
    threshold      TEXT,
    passed         BOOLEAN NOT NULL,
    detail         JSONB
);
CREATE INDEX IF NOT EXISTS check_results_run_idx ON dq.check_results (run_id);

CREATE TABLE IF NOT EXISTS dq.incidents (
    id               BIGSERIAL PRIMARY KEY,
    detected_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    target_schema    TEXT NOT NULL DEFAULT 'raw',   -- 'sandbox' for fault-test incidents
    root_cause_table TEXT NOT NULL,
    severity         TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'open',
    title            TEXT NOT NULL,
    likely_cause     TEXT,
    owner            TEXT,
    failed_checks    JSONB NOT NULL,
    affected_assets  JSONB NOT NULL DEFAULT '[]',
    confirmed_real   BOOLEAN,                        -- set by a human after review
    resolved_at      TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS dq.fault_log (
    id           BIGSERIAL PRIMARY KEY,
    trial_id     TEXT NOT NULL,
    fault_type   TEXT NOT NULL,
    injected_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    target       TEXT NOT NULL,
    details      JSONB
);

CREATE TABLE IF NOT EXISTS dq.schema_snapshots (
    schema_name  TEXT NOT NULL,
    table_name   TEXT NOT NULL,
    captured_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    columns      JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS schema_snapshots_idx ON dq.schema_snapshots (schema_name, table_name, captured_at DESC);

CREATE TABLE IF NOT EXISTS dq.response_shapes (
    source       TEXT NOT NULL,
    endpoint     TEXT NOT NULL,
    captured_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    keys         JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS response_shapes_idx ON dq.response_shapes (source, endpoint, captured_at DESC);
