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
            SELECT observed_at, building_id, rolling_avg_kw, overload_threshold_kw
            FROM building_power_metrics
            WHERE observed_at >= NOW() - INTERVAL '5 minutes'
            ORDER BY observed_at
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

    series = metrics.melt(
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


st.set_page_config(page_title="Campus Power Monitor", layout="wide")
st.title("Campus Power Monitor")
live_dashboard()
