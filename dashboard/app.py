"""
dashboard/app.py
----------------
MobiMart Owner Dashboard — Streamlit entry point.

Run with:
    streamlit run dashboard/app.py

Pages:
  1. Overview        – chain-wide KPIs, budget donut, store map
  2. Store Detail    – per-store inventory, trends, recommendations
  3. Risk & EOL      – capital at risk, EOL actions
  4. Financial Impact – engine vs baseline comparison
  5. Simulator       – live scenario: mark EOL, introduce successor
"""

import sys
import os

# ensure project root is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st

from db.schema import get_connection
from engine.output import get_latest_run_id

# import page renderers
from dashboard.components.overview import render_overview
from dashboard.components.store_detail import render_store_detail
from dashboard.components.risk_eol import render_risk_eol
from dashboard.components.financial_impact import render_financial_impact
from dashboard.components.simulator import render_simulator

# ── page config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="MobiMart Dashboard",
    page_icon="📱",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── database connection ───────────────────────────────────────────────────────

DB_PATH = "db/mobimart.db"

# cache_resource is correct for connections — but we need check_same_thread=False
# which is already set in get_connection() via schema.py
@st.cache_resource
def _get_conn():
    return get_connection(DB_PATH)

conn = _get_conn()

# ── sidebar navigation ────────────────────────────────────────────────────────

st.sidebar.title("📱 MobiMart")
st.sidebar.caption("Inventory Planning Dashboard")
st.sidebar.divider()

page = st.sidebar.radio(
    "Navigate",
    options=[
        "🏠 Overview",
        "🏪 Store Detail",
        "⚠️ Risk & EOL",
        "💰 Financial Impact",
        "🎮 Simulator",
    ],
    label_visibility="collapsed",
)

# Latest run selector
import pandas as pd
runs_df = pd.read_sql_query(
    "SELECT run_id, week_start_date, run_mode FROM plan_runs ORDER BY run_id DESC LIMIT 20",
    conn,
)

if runs_df.empty:
    st.warning("No plan runs found. Run `python engine/pipeline.py` first.")
    st.stop()

run_options = {
    f"Run {r['run_id']} – {r['week_start_date']} ({r['run_mode']})": r["run_id"]
    for _, r in runs_df.iterrows()
}
st.sidebar.divider()
selected_label = st.sidebar.selectbox("Plan run", list(run_options.keys()))
run_id = run_options[selected_label]

st.sidebar.divider()
st.sidebar.caption(f"DB: `{DB_PATH}`")

# ── route to page ─────────────────────────────────────────────────────────────

if page == "🏠 Overview":
    render_overview(conn, run_id)

elif page == "🏪 Store Detail":
    stores_df = pd.read_sql_query(
        "SELECT store_id, store_name, city FROM stores ORDER BY store_id", conn
    )
    store_options = {
        f"{r['store_name']} ({r['city']})": r["store_id"]
        for _, r in stores_df.iterrows()
    }
    selected_store_label = st.sidebar.selectbox("Store", list(store_options.keys()))
    selected_store_id = store_options[selected_store_label]
    render_store_detail(conn, selected_store_id, run_id)

elif page == "⚠️ Risk & EOL":
    render_risk_eol(conn, run_id)

elif page == "💰 Financial Impact":
    render_financial_impact(conn, run_id)

elif page == "🎮 Simulator":
    render_simulator(conn)
