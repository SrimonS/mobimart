"""
dashboard/pages/financial_impact.py
-------------------------------------
Page 4: Engine vs Baseline financial comparison.
"""

import sqlite3
import pandas as pd
import plotly.express as px
import streamlit as st


def _load_financial_data(conn, run_id: int) -> dict:
    comp = pd.read_sql_query(
        "SELECT * FROM baseline_comparison WHERE run_id = ?",
        conn,
        params=(run_id,),
    )

    run = pd.read_sql_query(
        "SELECT * FROM plan_runs WHERE run_id = ?",
        conn,
        params=(run_id,),
    ).iloc[0]

    store_margin = pd.read_sql_query(
        """
        SELECT r.store_id, s.store_name, s.city,
               SUM(r.projected_margin_inr) AS engine_margin,
               SUM(r.reorder_units)        AS engine_units
        FROM   weekly_recommendations r
        JOIN   stores s ON r.store_id = s.store_id
        WHERE  r.run_id = ? AND r.budget_allocated = 1 AND r.action_type = 'order'
        GROUP  BY r.store_id, s.store_name, s.city
        """,
        conn,
        params=(run_id,),
    )

    return {"comp": comp, "run": run, "store_margin": store_margin}


def render_financial_impact(conn: sqlite3.Connection, run_id: int) -> None:
    st.title("💰 Financial Impact: Engine vs Baseline")
    st.caption(f"Plan run #{run_id}")

    data = _load_financial_data(conn, run_id)
    comp = data["comp"]
    run = data["run"]
    store_margin = data["store_margin"]

    if comp.empty:
        st.warning("No baseline comparison data for this run.")
        return

    row = comp.iloc[0]
    improvement = float(row["margin_improvement_pct"])
    eng_margin = float(row["engine_projected_margin_inr"])
    bas_margin = float(row["baseline_projected_margin_inr"])
    units_reallocated = int(row["units_reallocated"])
    stores_improved = int(row["stores_improved"])
    delta_margin = eng_margin - bas_margin

    st.info(
        f"**Engine reallocates {units_reallocated:,} units across {stores_improved} stores "
        f"for ₹{delta_margin:,.0f} additional gross margin ({improvement:+.1f}%)**"
    )

    st.divider()

    # ── KPI cards ─────────────────────────────────────────────────────────────
    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Engine Margin",
        f"₹{eng_margin / 1e5:.1f} L",
        delta=f"{improvement:+.1f}% vs baseline",
        delta_color="normal" if improvement >= 0 else "inverse",
    )
    c2.metric("Baseline Margin", f"₹{bas_margin / 1e5:.1f} L")
    c3.metric("Stores Outperforming Baseline", f"{stores_improved} / 25")

    st.divider()

    # ── side-by-side bar ──────────────────────────────────────────────────────
    st.subheader("Projected Revenue & Margin Comparison")
    compare_data = pd.DataFrame({
        "Metric": ["Revenue", "Revenue", "Gross Margin", "Gross Margin"],
        "Source": ["Engine", "Baseline", "Engine", "Baseline"],
        "Value (₹)": [
            float(row["engine_projected_revenue_inr"]),
            float(row["baseline_projected_revenue_inr"]),
            eng_margin,
            bas_margin,
        ],
    })
    fig_compare = px.bar(
        compare_data,
        x="Metric",
        y="Value (₹)",
        color="Source",
        barmode="group",
        color_discrete_map={"Engine": "#28a745", "Baseline": "#6c757d"},
        text_auto=".2s",
    )
    fig_compare.update_layout(height=350, margin=dict(t=20, b=10, l=10, r=10))
    st.plotly_chart(fig_compare, use_container_width=True)

    st.divider()

    # ── per-store margin breakdown ────────────────────────────────────────────
    st.subheader("Per-Store Engine Margin")
    if not store_margin.empty:
        store_margin["label"] = store_margin["store_name"] + " (" + store_margin["city"] + ")"
        fig_store = px.bar(
            store_margin.sort_values("engine_margin"),
            x="engine_margin",
            y="label",
            orientation="h",
            labels={"engine_margin": "Projected Margin (₹)", "label": ""},
            color="engine_margin",
            color_continuous_scale="Greens",
        )
        fig_store.update_layout(
            coloraxis_showscale=False,
            height=max(300, len(store_margin) * 22),
            margin=dict(t=10, b=10, l=10, r=10),
        )
        st.plotly_chart(fig_store, use_container_width=True)

    # ── scorecard ─────────────────────────────────────────────────────────────
    st.divider()
    st.subheader("📊 Official Scorecard: Engine vs Baseline")

    scorecard_df = pd.read_sql_query(
        "SELECT metric, engine_value, baseline_value, unit, engine_wins "
        "FROM scorecard WHERE run_id = ? ORDER BY scorecard_id",
        conn, params=(run_id,),
    )

    if not scorecard_df.empty:
        scorecard_df["Engine"] = scorecard_df.apply(
            lambda r: f"{r['engine_value']:,.2f} {r['unit']}", axis=1
        )
        scorecard_df["Baseline"] = scorecard_df.apply(
            lambda r: f"{r['baseline_value']:,.2f} {r['unit']}", axis=1
        )
        scorecard_df["Result"] = scorecard_df["engine_wins"].map(
            {1: "✅ Engine wins", 0: "❌ Baseline wins"}
        )
        st.dataframe(
            scorecard_df[["metric", "Engine", "Baseline", "Result"]].rename(
                columns={"metric": "Metric"}
            ),
            use_container_width=True,
            hide_index=True,
        )

        wins = int(scorecard_df["engine_wins"].sum())
        total = len(scorecard_df)
        st.caption(f"Engine wins {wins}/{total} metrics vs the naive baseline.")
    else:
        st.info("No scorecard data for this run. Re-run the pipeline to generate it.")

    # ── summary table ─────────────────────────────────────────────────────────
    st.divider()
    st.subheader("Summary Table")
    eng_rev = float(row["engine_projected_revenue_inr"])
    bas_rev = float(row["baseline_projected_revenue_inr"])
    summary_rows = {
        "Metric": [
            "Total Spend (₹)",
            "Projected Revenue (₹)",
            "Gross Margin (₹)",
            "Margin %",
            "Units Recommended",
            "Stores Improved",
        ],
        "Engine": [
            f"₹{float(row['engine_total_cost_inr']):,.0f}",
            f"₹{eng_rev:,.0f}",
            f"₹{eng_margin:,.0f}",
            f"{eng_margin / max(eng_rev, 1) * 100:.1f}%",
            str(int(run["units_recommended"] or 0)),
            f"{stores_improved} / 25",
        ],
        "Baseline": [
            f"₹{float(row['baseline_total_cost_inr']):,.0f}",
            f"₹{bas_rev:,.0f}",
            f"₹{bas_margin:,.0f}",
            f"{bas_margin / max(bas_rev, 1) * 100:.1f}%",
            "—",
            "—",
        ],
    }
    st.dataframe(
        pd.DataFrame(summary_rows),
        use_container_width=True,
        hide_index=True,
    )
