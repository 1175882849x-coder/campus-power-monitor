from store_readings import run_consumer

GROUP_ID = "campus-power-metrics"

INSERT_METRIC = """
WITH reading AS (
    SELECT %(event_id)s::uuid AS event_id,
           %(observed_at)s::timestamptz AS observed_at,
           %(building_id)s::text AS building_id,
           %(power_kw)s::double precision AS power_kw,
           %(baseline_kw)s::double precision * 1.10 AS overload_threshold_kw
),
metric AS (
    SELECT reading.*,
           (COALESCE(history.total_kw, 0) + reading.power_kw)
               / (history.sample_count + 1) AS rolling_avg_kw,
           history.sample_count + 1 AS sample_count
    FROM reading
    CROSS JOIN LATERAL (
        SELECT SUM(power_kw) AS total_kw, COUNT(*) AS sample_count
        FROM building_power_metrics
        WHERE building_id = reading.building_id
          AND observed_at > reading.observed_at - INTERVAL '60 seconds'
          AND observed_at <= reading.observed_at
          AND event_id <> reading.event_id
    ) AS history
)
INSERT INTO building_power_metrics (
    event_id, observed_at, building_id, power_kw, rolling_avg_kw,
    sample_count, overload_threshold_kw, is_overload
)
SELECT event_id, observed_at, building_id, power_kw, rolling_avg_kw,
       sample_count, overload_threshold_kw, rolling_avg_kw > overload_threshold_kw
FROM metric
ON CONFLICT (event_id) DO NOTHING
"""


if __name__ == "__main__":
    try:
        run_consumer(GROUP_ID, INSERT_METRIC, "Computed")
    except KeyboardInterrupt:
        print("Consumer stopped.")
