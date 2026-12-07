import os
from pathlib import Path

import altair as alt
import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))


def read_dashboard_data():
    database_url = os.getenv("DATABASE_URL")
    connection_options = (
        {"conninfo": database_url}
        if database_url
        else {
            "host": "127.0.0.1",
            "port": 5432,
            "dbname": "campus_power",
            "user": "campus",
            "password": os.environ["POSTGRES_PASSWORD"],
        }
    )
    with psycopg.connect(**connection_options, connect_timeout=3) as connection:
        frames = []
        queries = (
            """
            SELECT observed_at, building_id, power_kw
            FROM power_readings
            WHERE observed_at >= NOW() - INTERVAL '5 minutes'
            ORDER BY observed_at
            """,
            """
            SELECT observed_at, building_id, power_kw, rolling_avg_kw,
                   overload_threshold_kw, next_power_forecast_kw
            FROM building_power_metrics
            WHERE observed_at >= NOW() - INTERVAL '5 minutes'
            ORDER BY observed_at, event_id
            """,
        )
        for query in queries:
            cursor = connection.execute(query)
            frame = pd.DataFrame(
                cursor.fetchall(),
                columns=[column.name for column in cursor.description],
            )
            frame["observed_at"] = pd.to_datetime(frame["observed_at"], utc=True)
            frames.append(frame)
        return tuple(frames)


@st.fragment(run_every="3s")
def live_dashboard():
    try:
        readings, metrics = read_dashboard_data()
    except (psycopg.Error, KeyError):
        st.error("The dashboard could not connect to the data store.")
        return

    if readings.empty:
        st.info("Waiting for power readings from the last five minutes.")
        return

    latest = readings.drop_duplicates("building_id", keep="last")
    total, buildings, peak = st.columns(3)
    total.metric("Latest combined load", f"{latest['power_kw'].sum():,.1f} kW")
    buildings.metric("Reporting buildings", len(latest))
    peak.metric("Highest reading in 5 min", f"{readings['power_kw'].max():,.1f} kW")
    last_reading = readings["observed_at"].max()
    st.caption(f"Latest reading at {last_reading:%H:%M:%S} UTC")

    time_axis = alt.X("observed_at:T", title="Time (UTC)", scale=alt.Scale(type="utc"))
    building_color = alt.Color("building_id:N", title="Building")
    st.subheader("Power readings over time")
    st.altair_chart(
        alt.Chart(readings).mark_line(point=True).encode(
            x=time_axis,
            y=alt.Y("power_kw:Q", title="Power (kW)", scale=alt.Scale(zero=False)),
            color=building_color,
            tooltip=["building_id:N", "power_kw:Q"],
        )
    )

    st.subheader("Latest load by building")
    st.altair_chart(
        alt.Chart(latest).mark_bar().encode(
            x=alt.X("power_kw:Q", title="Power (kW)"),
            y=alt.Y("building_id:N", title="Building", sort="-x"),
            color=building_color,
            tooltip=["building_id:N", "power_kw:Q"],
        )
    )

    st.subheader("60-second rolling load and overload thresholds")
    if metrics.empty:
        st.info("Waiting for the stream processor to publish rolling averages.")
        return

    series = metrics.drop(columns=["power_kw"]).melt(
        id_vars=["observed_at", "building_id"],
        value_vars=["rolling_avg_kw", "overload_threshold_kw"],
        var_name="series",
        value_name="power_kw",
    )
    series["series"] = series["series"].map(
        {"rolling_avg_kw": "Rolling average", "overload_threshold_kw": "Overload threshold"}
    )
    st.altair_chart(
        alt.Chart(series).mark_line().encode(
            x=time_axis,
            y=alt.Y("power_kw:Q", title="Power (kW)", scale=alt.Scale(zero=False)),
            color=building_color,
            strokeDash=alt.StrokeDash("series:N", title="Series"),
            tooltip=["building_id:N", "series:N", "power_kw:Q"],
        )
    )


    show_forecast_results(metrics, time_axis, building_color)


def show_forecast_results(metrics, time_axis, building_color):
    st.subheader("Next-reading forecast")
    latest = metrics.drop_duplicates("building_id", keep="last")
    forecasts = latest.dropna(subset=["next_power_forecast_kw"])
    if forecasts.empty:
        st.info("Collecting training samples for the next-reading forecast.")
        return

    st.dataframe(
        forecasts[["building_id", "power_kw", "next_power_forecast_kw"]].rename(
            columns={
                "building_id": "Building",
                "power_kw": "Latest reading (kW)",
                "next_power_forecast_kw": "Next forecast (kW)",
            }
        ).round(2),
        hide_index=True,
    )
    groups = metrics.groupby("building_id")
    previous = groups[["next_power_forecast_kw", "power_kw", "observed_at"]].shift()
    timely = (metrics["observed_at"] - previous["observed_at"]) <= pd.Timedelta(seconds=15)
    scored = timely & previous["next_power_forecast_kw"].notna()
    if not scored.any():
        st.info("Waiting for actual readings to score the forecasts.")
        return

    results = metrics.loc[scored, ["observed_at", "building_id", "power_kw"]].copy()
    results["Forecast"] = previous.loc[scored, "next_power_forecast_kw"]
    results["Last reading"] = previous.loc[scored, "power_kw"]
    model_mae = (results["Forecast"] - results["power_kw"]).abs().mean()
    baseline_mae = (results["Last reading"] - results["power_kw"]).abs().mean()
    st.caption(
        f"{len(results)} scored readings in the last five minutes. "
        f"Mean absolute error: model {model_mae:.2f} kW, "
        f"last-reading baseline {baseline_mae:.2f} kW."
    )
    lines = results.rename(columns={"power_kw": "Actual"}).melt(
        id_vars=["observed_at", "building_id"],
        value_vars=["Actual", "Forecast"],
        var_name="series",
        value_name="power_kw",
    )
    st.altair_chart(
        alt.Chart(lines).mark_line(point=True).encode(
            x=time_axis,
            y=alt.Y("power_kw:Q", title="Power (kW)", scale=alt.Scale(zero=False)),
            color=building_color,
            strokeDash=alt.StrokeDash("series:N", title="Series"),
            tooltip=["building_id:N", "series:N", "power_kw:Q"],
        )
    )


st.set_page_config(page_title="Campus Power Monitor", layout="wide")
st.title("Campus Power Monitor")
live_dashboard()
