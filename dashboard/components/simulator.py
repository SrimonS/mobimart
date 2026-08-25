"""
dashboard/pages/simulator.py
------------------------------
Page 5: Live Scenario Simulator.
"""

import sqlite3
import sys
import os

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from engine.output import get_latest_run_id, load_phones
from engine.pipeline import run_weekly_plan


def render_simulator(conn: sqlite3.Connection) -> None:
    st.title("🎮 Live Scenario Simulator")
    st.caption(
        "Test 'what-if' scenarios before committing. "
        "Results are not saved unless you click Commit."
    )

    phones_df = load_phones(conn)

    st.subheader("Scenario Controls")
    col_left, col_right = st.columns(2)

    with col_left:
        phone_options = {
            f"{r['brand']} {r['model_name']} (ID {r['phone_id']})": int(r["phone_id"])
            for _, r in phones_df.iterrows()
        }

        mark_eol_labels = st.multiselect(
            "📍 Mark as EOL (stop new orders)",
            options=list(phone_options.keys()),
            default=[],
        )
        mark_eol_ids = [phone_options[l] for l in mark_eol_labels]

        eol_phones = phones_df[phones_df["is_eol"] == 1]
        eol_options = [
            f"{r['brand']} {r['model_name']} (ID {r['phone_id']})"
            for _, r in eol_phones.iterrows()
        ]
        unmark_eol_labels = st.multiselect(
            "✅ Un-mark EOL (resume orders)",
            options=eol_options,
            default=[],
        )
        unmark_eol_ids = [phone_options[l] for l in unmark_eol_labels]

    with col_right:
        budget_cr = st.slider(
            "💸 Weekly Budget (₹ Crore)",
            min_value=1.0, max_value=8.0, value=4.0, step=0.5,
        )
        budget_inr = budget_cr * 1e7

        st.write("**Introduce a New/Successor Phone (optional)**")
        add_new_phone = st.checkbox("Add a new flagship phone to the catalog")
        new_phone_row = None
        if add_new_phone:
            with st.expander("New phone details", expanded=True):
                brand = st.text_input("Brand", value="Samsung")
                model = st.text_input("Model Name", value="Galaxy S25 Ultra")
                tier = st.selectbox(
                    "Price Tier", ["budget", "mid", "premium", "flagship"], index=3
                )
                mrp = st.number_input(
                    "MRP (₹)", min_value=5000, max_value=300000, value=149999
                )
                margin_pct = st.slider("Gross Margin %", 10, 40, 26) / 100
                cost = round(mrp * (1 - margin_pct), 2)
                st.write(f"Cost price (auto): ₹{cost:,.0f}")
                new_phone_row = {
                    "phone_id": int(phones_df["phone_id"].max()) + 1,
                    "brand": brand,
                    "model_name": model,
                    "sku": f"SKU-SIM-{int(phones_df['phone_id'].max()) + 1:04d}",
                    "price_tier": tier,
                    "mrp_inr": float(mrp),
                    "cost_inr": cost,
                    "gross_margin_pct": margin_pct,
                    "launch_date": "2025-08-01",
                    "is_eol": 0,
                    "successor_phone_id": None,
                }

    st.divider()

    if st.button("▶ Run Simulation", type="primary"):
        scenario_params: dict = {
            "mark_eol": mark_eol_ids,
            "unmark_eol": unmark_eol_ids,
        }
        if new_phone_row:
            scenario_params["new_phone"] = new_phone_row

        with st.spinner("Running simulation..."):
            try:
                sim_run_id = run_weekly_plan(
                    db_path="db/mobimart.db",
                    budget_inr=budget_inr,
                    mode="simulation",
                    scenario_params=scenario_params,
                )
                st.session_state["sim_run_id"] = sim_run_id
                st.success(f"Simulation complete — run #{sim_run_id}")
            except Exception as e:
                st.error(f"Simulation failed: {e}")
                return

    # ── comparison panel ──────────────────────────────────────────────────────
    if "sim_run_id" in st.session_state:
        sim_run_id = st.session_state["sim_run_id"]
        latest_auto = get_latest_run_id(conn, mode="auto")

        if latest_auto is None:
            st.warning("No baseline auto-run found to compare against.")
            return

        def _load_comp(run_id: int) -> pd.Series:
            df = pd.read_sql_query(
                "SELECT * FROM baseline_comparison WHERE run_id = ?",
                conn, params=(run_id,),
            )
            return df.iloc[0] if not df.empty else pd.Series(dtype=float)

        def _load_run(run_id: int) -> pd.Series:
            df = pd.read_sql_query(
                "SELECT * FROM plan_runs WHERE run_id = ?",
                conn, params=(run_id,),
            )
            return df.iloc[0] if not df.empty else pd.Series(dtype=float)

        sim_comp = _load_comp(sim_run_id)
        cur_comp = _load_comp(latest_auto)

        st.subheader("Simulation vs Current Plan")
        col1, col2 = st.columns(2)

        def _show_kpis(label: str, comp: pd.Series, col) -> None:
            if comp.empty:
                col.warning(f"No data for {label}")
                return
            col.markdown(f"**{label}**")
            col.metric(
                "Projected Margin",
                f"₹{float(comp['engine_projected_margin_inr']) / 1e5:.1f} L",
            )
            col.metric(
                "Budget Used",
                f"₹{float(comp['engine_total_cost_inr']) / 1e7:.2f} Cr",
            )
            col.metric(
                "vs Baseline",
                f"{float(comp['margin_improvement_pct']):+.1f}%",
            )
            col.metric("Units Reallocated", int(comp["units_reallocated"]))

        _show_kpis(f"Current Plan (run #{latest_auto})", cur_comp, col1)
        _show_kpis(f"Simulation (run #{sim_run_id})", sim_comp, col2)

        st.divider()

        comparison_chart = pd.DataFrame({
            "Plan": ["Current Plan", "Simulation"],
            "Gross Margin (₹)": [
                float(cur_comp.get("engine_projected_margin_inr", 0)),
                float(sim_comp.get("engine_projected_margin_inr", 0)),
            ],
        })
        fig = px.bar(
            comparison_chart,
            x="Plan",
            y="Gross Margin (₹)",
            color="Plan",
            color_discrete_map={"Current Plan": "#6c757d", "Simulation": "#007bff"},
            text_auto=".2s",
        )
        fig.update_layout(showlegend=False, height=300, margin=dict(t=10, b=10))
        st.plotly_chart(fig, use_container_width=True)

        st.divider()
        st.warning(
            "Simulations are saved with `run_mode='simulation'` and do not affect "
            "the main dashboard. Click below to promote this simulation as the active plan."
        )
        if st.button("✅ Commit Simulation as Active Plan"):
            conn.execute(
                "UPDATE plan_runs SET run_mode = 'auto' WHERE run_id = ?",
                (sim_run_id,),
            )
            conn.commit()
            st.success(f"Run #{sim_run_id} is now the active plan. Reload the dashboard.")
            st.session_state.pop("sim_run_id", None)
