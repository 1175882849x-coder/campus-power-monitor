CREATE TABLE IF NOT EXISTS power_readings (
    event_id UUID PRIMARY KEY,
    observed_at TIMESTAMPTZ NOT NULL,
    building_id TEXT NOT NULL,
    building_type TEXT NOT NULL,
    power_kw DOUBLE PRECISION NOT NULL,
    baseline_kw DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS building_power_metrics (
    event_id UUID PRIMARY KEY,
    observed_at TIMESTAMPTZ NOT NULL,
    building_id TEXT NOT NULL,
    power_kw DOUBLE PRECISION NOT NULL,
    rolling_avg_kw DOUBLE PRECISION NOT NULL,
    sample_count INTEGER NOT NULL,
    overload_threshold_kw DOUBLE PRECISION NOT NULL,
    is_overload BOOLEAN NOT NULL
);

CREATE INDEX IF NOT EXISTS building_power_metrics_building_time_idx
    ON building_power_metrics (building_id, observed_at);

ALTER TABLE building_power_metrics
    ADD COLUMN IF NOT EXISTS next_power_forecast_kw DOUBLE PRECISION;
