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
),
forecast AS (
    SELECT metric.*,
           CASE WHEN model.training_pairs >= 12 THEN
               model.intercept + model.slope * metric.power_kw
           END AS next_power_forecast_kw
    FROM metric
    CROSS JOIN LATERAL (
        SELECT REGR_COUNT(power_kw, previous_kw) AS training_pairs,
               REGR_INTERCEPT(power_kw, previous_kw) AS intercept,
               REGR_SLOPE(power_kw, previous_kw) AS slope
        FROM (
            SELECT power_kw,
                   CASE WHEN observed_at - LAG(observed_at) OVER sequence
                                  <= INTERVAL '15 seconds'
                        THEN LAG(power_kw) OVER sequence END AS previous_kw
            FROM (
                (SELECT event_id, observed_at, power_kw
                 FROM building_power_metrics
                 WHERE building_id = metric.building_id
                   AND (observed_at, event_id) < (metric.observed_at, metric.event_id)
                 ORDER BY observed_at DESC, event_id DESC
                 LIMIT 120)
                UNION ALL
                SELECT metric.event_id, metric.observed_at, metric.power_kw
            ) AS readings
            WINDOW sequence AS (ORDER BY observed_at, event_id)
        ) AS pairs
    ) AS model
)
INSERT INTO building_power_metrics (
    event_id, observed_at, building_id, power_kw, rolling_avg_kw,
    sample_count, overload_threshold_kw, is_overload, next_power_forecast_kw
)
SELECT event_id, observed_at, building_id, power_kw, rolling_avg_kw,
       sample_count, overload_threshold_kw, rolling_avg_kw > overload_threshold_kw,
       next_power_forecast_kw
FROM forecast
ON CONFLICT (event_id) DO NOTHING
"""


if __name__ == "__main__":
    try:
        run_consumer(GROUP_ID, INSERT_METRIC, "Computed")
    except KeyboardInterrupt:
        print("Consumer stopped.")
