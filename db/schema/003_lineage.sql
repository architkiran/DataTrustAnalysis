-- Slim copy of the dbt manifest so a separately hosted API can serve lineage without the dbt files.
CREATE TABLE IF NOT EXISTS dq.lineage_snapshots (
    id           BIGSERIAL PRIMARY KEY,
    captured_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    manifest     JSONB NOT NULL
);
