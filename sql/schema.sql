CREATE TABLE measurements (
    id uuid PRIMARY KEY,
    machine text NOT NULL,
    source text NOT NULL CHECK (source IN ('manual', 'replay')),
    features jsonb NOT NULL,
    actual_failure boolean,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at timestamptz,
    completed_at timestamptz,
    score double precision CHECK (score BETWEEN 0 AND 1),
    alert boolean,
    model_version text,
    inference_ms double precision CHECK (inference_ms >= 0),
    CHECK ((completed_at IS NULL AND score IS NULL AND alert IS NULL AND model_version IS NULL AND inference_ms IS NULL)
        OR (completed_at IS NOT NULL AND score IS NOT NULL AND alert IS NOT NULL AND model_version IS NOT NULL AND inference_ms IS NOT NULL))
);
CREATE INDEX measurements_history ON measurements (created_at DESC, id DESC);
CREATE INDEX measurements_outbox ON measurements (created_at, id) WHERE published_at IS NULL;

CREATE VIEW equipment_metrics AS
SELECT id, created_at, completed_at, machine, source, score, alert, actual_failure, model_version,
       inference_ms, extract(epoch FROM completed_at - created_at) * 1000 AS latency_ms,
       CASE WHEN completed_at IS NOT NULL THEN 'scored'
            WHEN published_at IS NOT NULL THEN 'queued' ELSE 'accepted' END AS status
FROM measurements;

CREATE ROLE grafana_reader LOGIN PASSWORD 'grafana-demo';
GRANT SELECT ON equipment_metrics TO grafana_reader;
