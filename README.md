# Campus Power Monitor

**Public dashboard:** [Campus Power Monitor](https://misc-pays-delivered-emperor.trycloudflare.com)

Campus Power Monitor simulates electric meter readings for a library, a dorm,
and a laboratory. The dashboard shows the latest load across the campus and
how each building's load compares with its overload threshold.

## Data source

The Python generator emits one synthetic reading per second, cycling through
the three buildings until stopped. Each building has its own demand baseline.
New readings start from the previous value, drift toward the baseline, and
include Gaussian noise. All event timestamps are in UTC.

| Field | Meaning |
| --- | --- |
| `event_id` | Unique UUID for the reading |
| `observed_at` | UTC event timestamp |
| `building_id` | Building identifier |
| `building_type` | Academic, residential, or laboratory category |
| `power_kw` | Simulated instantaneous demand in kilowatts |
| `baseline_kw` | Typical demand for that building in kilowatts |

## Architecture

```mermaid
flowchart LR
    Producer["Synthetic meter generator and Kafka producer"]
    Kafka["Kafka topic: campus-power-readings"]
    Storage["Storage consumer: campus-power-storage"]
    Metrics["Metrics consumer: campus-power-metrics"]
    Raw[("PostgreSQL: power_readings")]
    Derived[("PostgreSQL: building_power_metrics")]
    Dashboard["Streamlit dashboard"]

    Producer --> Kafka
    Kafka --> Storage --> Raw --> Dashboard
    Kafka --> Metrics --> Derived --> Dashboard
```

The Kafka message key is `building_id` so readings from the same building go
to the same partition and maintain their Kafka order. Each consumer group
receives the full stream independently.

For every reading, the metrics consumer computes the building's average demand
over the preceding 60 seconds, including the new reading. It records the sample
count and flags overload when the average exceeds 110% of the building's
baseline. Both consumers write to PostgreSQL before committing their Kafka
offset. Each table uses `event_id` as its primary key to handle replays.

## Run locally

1. Install Python 3.14 and start Docker with Compose. From the project root,
   prepare the environment:

   ```sh
   cp -n .env.example .env
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

   Set a local database password in `.env` before first starting PostgreSQL.

2. Start Kafka and PostgreSQL:

   ```sh
   docker compose up -d
   docker compose exec -T postgres pg_isready -h 127.0.0.1 -U campus -d campus_power
   ```

   Wait for PostgreSQL to report `accepting connections`, then load the
   schema and create the Kafka topic:

   ```sh
   docker compose exec -T postgres psql -v ON_ERROR_STOP=1 \
     -U campus -d campus_power < schema.sql

   docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh \
     --bootstrap-server localhost:9092 \
     --create --if-not-exists --topic campus-power-readings \
     --partitions 3 --replication-factor 1
   ```

   If the Kafka command runs before the broker is ready, wait a few seconds
   and rerun it.

3. Run these four commands in separate terminals from the project root:

   ```sh
   .venv/bin/python generate_readings.py
   .venv/bin/python store_readings.py
   .venv/bin/python compute_metrics.py
   .venv/bin/python -m streamlit run dashboard.py
   ```

4. Open [the local dashboard](http://localhost:8501). Leave all four programs
   running for at least five minutes. Watch the latest reading timestamp
   advance without reloading the page. Run the following query twice to
   confirm both table counts grow:

   ```sh
   docker compose exec -T postgres psql -U campus -d campus_power \
     -c 'SELECT (SELECT COUNT(*) FROM power_readings) AS raw_rows, (SELECT COUNT(*) FROM building_power_metrics) AS metric_rows;'
   ```

## Outcome

The local end-to-end run confirmed that all three buildings produced fresh
rows in both database tables. The dashboard refreshes every three seconds
and shows combined load, reporting buildings, and the highest reading over
the last five minutes. Its charts show power over time, latest load by
building, and the 60-second rolling averages alongside overload thresholds.

The dashboard supports a `DATABASE_URL` environment variable for a hosted
PostgreSQL connection. A deployment also needs a running Kafka broker,
producer, and both consumers to keep that database current.

## Sequential modeling extension

The metrics consumer fits a separate first-order autoregressive model for
each building as readings arrive. It predicts the next power reading from
the current reading, using up to 120 recent consecutive pairs with at least
12 training pairs. Pairs separated by more than 15 seconds are excluded.
Forecasts are stored in PostgreSQL when issued. The dashboard scores each
stored forecast against the next observed reading and compares both methods
on the same events. The baseline predicts that the next reading will equal
the last reading. The chart aligns each forecast with its actual target time.

A local live run scored 1,391 one-step forecasts during approximately 23 minutes
on December 7, 2026, from 10:11 to 10:34 UTC.

| Building | Scored forecasts | Model MAE (kW) | Last-reading baseline MAE (kW) |
| --- | ---: | ---: | ---: |
| Dorm A | 464 | 1.649 | 1.691 |
| Library | 463 | 1.640 | 1.692 |
| Science Hall | 464 | 1.624 | 1.695 |

The model improved slightly for all three buildings in this run. The synthetic
generator drifts toward each building's baseline, so a model that learns that
pattern can improve on holding the last value constant. The improvement is
specific to this simulation and evaluation window. Live scores vary, and the
baseline can perform better in shorter windows.

For an existing local setup, reapply `schema.sql` and restart
`compute_metrics.py` to enable forecasts while preserving prior readings.
