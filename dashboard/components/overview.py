"""
dashboard/pages/overview.py
----------------------------
Page 1: Chain-wide overview — KPI cards, budget donut, store map, top phones.
"""

import sqlite3
import pandas as pd
import plotly.express as px
import streamlit as st


def _load_overview_data(conn, run_id: int) -> dict:
    """Load all data needed for the overview page."""
    run = pd.read_sql_query(
        "SELECT * FROM plan_runs WHERE run_id = ?", conn, params=(run_id,)
    ).iloc[0]

    budget_comp = pd.read_sql_query(
        "SELECT * FROM baseline_comparison WHERE run_id = ?", conn, params=(run_id,)
    )

    recs = pd.read_sql_query(
        """
        SELECT r.store_id, r.phone_id, r.reorder_units, r.action_type,
               r.projected_margin_inr, r.budget_allocated,
               p.price_tier, p.cost_inr,
               s.city, s.tier AS store_tier, s.latitude, s.longitude,
               s.store_name
        FROM   weekly_recommendations r
        JOIN   phones p ON r.phone_id = p.phone_id
        JOIN   stores s ON r.store_id = s.store_id
        WHERE  r.run_id = ? AND r.budget_allocated = 1
        """,
        conn,
        params=(run_id,),
    )

    eol = pd.read_sql_query(
        "SELECT * FROM eol_classifications WHERE run_id = ?", conn, params=(run_id,)
    )

    inv_value = pd.read_sql_query(
        """
        SELECT SUM(i.units_on_hand * p.cost_inr) AS total_inv_value
        FROM   inventory i JOIN phones p ON i.phone_id = p.phone_id
        """,
        conn,
    )

    return {
        "run": run,
        "budget_comp": budget_comp,
        "recs": recs,
        "eol": eol,
        "inv_value": float(inv_value["total_inv_value"].iloc[0] or 0),
    }


def render_overview(conn: sqlite3.Connection, run_id: int) -> None:
    st.title("🏠 Chain-Wide Overview")
    st.caption(f"Plan run #{run_id}")

    data = _load_overview_data(conn, run_id)
    run = data["run"]
    recs = data["recs"]
    eol = data["eol"]
    inv_value = data["inv_value"]

    budget_comp = data["budget_comp"]
    margin_improvement = (
        float(budget_comp["margin_improvement_pct"].iloc[0])
        if not budget_comp.empty
        else 0.0
    )

    # ── KPI cards ─────────────────────────────────────────────────────────────
    col1, col2, col3, col4 = st.columns(4)

    total_budget = float(run["total_budget_inr"])
    allocated = float(run["allocated_budget_inr"])

    col1.metric(
        "Total Inventory Value",
        f"₹{inv_value / 1e7:.2f} Cr",
        help="Current on-hand stock value (cost price) across all 25 stores.",
    )
    col2.metric(
        "Budget Allocated",
        f"₹{allocated / 1e7:.2f} Cr",
        delta=f"{allocated / total_budget * 100:.1f}% of ₹4 Cr",
        help="How much of the ₹4 crore budget is committed this week.",
    )
    col3.metric(
        "Margin vs Baseline",
        f"{margin_improvement:+.1f}%",
        delta="engine wins" if margin_improvement > 0 else "check engine",
        delta_color="normal" if margin_improvement >= 0 else "inverse",
        help="% gross margin improvement compared to the naive last-month baseline.",
    )

    eol_risk = float(eol["capital_at_risk_inr"].sum()) if not eol.empty else 0.0
    col4.metric(
        "EOL Capital at Risk",
        f"₹{eol_risk / 1e5:.1f} L",
        delta=f"{len(eol)} EOL phone(s)",
        delta_color="inverse" if eol_risk > 0 else "off",
        help="Total inventory value tied up in end-of-life phone models.",
    )

    st.divider()

    # ── budget donut + store map ───────────────────────────────────────────────
    col_left, col_right = st.columns([1, 2])

    with col_left:
        st.subheader("Budget by Tier")
        if not recs.empty:
            recs["spend"] = recs["reorder_units"] * recs["cost_inr"]
            by_tier = recs.groupby("price_tier")["spend"].sum().reset_index()
            fig_donut = px.pie(
                by_tier,
                names="price_tier",
                values="spend",
                hole=0.55,
                color_discrete_sequence=px.colors.qualitative.Set2,
            )
            fig_donut.update_traces(textinfo="label+percent")
            fig_donut.update_layout(
                showlegend=False, margin=dict(t=10, b=10, l=10, r=10), height=300
            )
            st.plotly_chart(fig_donut, use_container_width=True)
        else:
            st.info("No allocation data for this run.")

    with col_right:
        st.subheader("Store Inventory Value (Map)")
        if not recs.empty:
            store_spend = (
                recs.groupby(["store_id", "city", "latitude", "longitude", "store_name"])["spend"]
                .sum()
                .reset_index()
            )
            fig_map = px.scatter_mapbox(
                store_spend,
                lat="latitude",
                lon="longitude",
                size="spend",
                color="city",
                hover_name="store_name",
                hover_data={"spend": ":,.0f", "latitude": False, "longitude": False},
                zoom=6,
                center={"lat": 14.5, "lon": 76.0},
                mapbox_style="carto-positron",
                size_max=30,
            )
            fig_map.update_layout(
                margin=dict(t=10, b=10, l=10, r=10), height=350
            )
            st.plotly_chart(fig_map, use_container_width=True)
        else:
            st.info("No store data to display.")

    st.divider()

    # ── 4-week recommendation performance ─────────────────────────────────────
    st.subheader("Last 4 Weeks: Recommendation Performance")

    runs_4w = pd.read_sql_query(
        """
        SELECT p.run_id, p.week_start_date,
               p.engine_projected_margin_inr,
               p.baseline_projected_margin_inr,
               p.margin_improvement_pct,
               p.allocated_budget_inr
        FROM   plan_runs p
        WHERE  p.run_mode = 'auto'
        ORDER  BY p.run_id DESC
        LIMIT  4
        """,
        conn,
    )

    if not runs_4w.empty:
        runs_4w = runs_4w.sort_values("run_id")
        fig_perf = px.line(
            runs_4w,
            x="week_start_date",
            y=["engine_projected_margin_inr", "baseline_projected_margin_inr"],
            markers=True,
            labels={
                "value": "Projected Margin (₹)",
                "week_start_date": "Week",
                "variable": "Source",
            },
            color_discrete_map={
                "engine_projected_margin_inr": "#28a745",
                "baseline_projected_margin_inr": "#6c757d",
            },
        )
        fig_perf.update_layout(height=280, margin=dict(t=10, b=10, l=10, r=10))
        st.plotly_chart(fig_perf, use_container_width=True)
    else:
        st.info("Run the pipeline multiple times to see performance trends.")

    st.divider()

    # ── top 10 phones by projected margin ─────────────────────────────────────
    st.subheader("Top 10 Phones by Projected Margin (This Week)")
    if not recs.empty:
        phones_df = pd.read_sql_query(
            "SELECT phone_id, brand, model_name FROM phones", conn
        )
        top_phones = (
            recs.groupby("phone_id")["projected_margin_inr"]
            .sum()
            .nlargest(10)
            .reset_index()
            .merge(phones_df, on="phone_id")
        )
        top_phones["label"] = top_phones["brand"] + " " + top_phones["model_name"]
        fig_bar = px.bar(
            top_phones.sort_values("projected_margin_inr"),
            x="projected_margin_inr",
            y="label",
            orientation="h",
            labels={"projected_margin_inr": "Projected Margin (₹)", "label": ""},
            color="projected_margin_inr",
            color_continuous_scale="Blues",
        )
        fig_bar.update_layout(
            coloraxis_showscale=False,
            margin=dict(t=10, b=10, l=10, r=20),
            height=400,
        )
        st.plotly_chart(fig_bar, use_container_width=True)
    else:
        st.info("No recommendation data available.")
