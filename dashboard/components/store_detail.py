"""
dashboard/pages/store_detail.py
--------------------------------
Page 2: Per-store drill-down — inventory table, sales sparklines, recommendations.
"""

import sqlite3
import pandas as pd
import plotly.express as px
import streamlit as st


def _load_store_data(conn, store_id: int, run_id: int) -> dict:
    store = pd.read_sql_query(
        "SELECT * FROM stores WHERE store_id = ?", conn, params=(store_id,)
    ).iloc[0]

    recs = pd.read_sql_query(
        """
        SELECT r.phone_id, r.recommended_units, r.reorder_units,
               r.projected_revenue_inr, r.projected_margin_inr,
               r.score, r.action_type, r.rationale, r.budget_allocated,
               p.brand, p.model_name, p.price_tier, p.mrp_inr, p.cost_inr,
               i.units_on_hand
        FROM   weekly_recommendations r
        JOIN   phones p  ON r.phone_id  = p.phone_id
        LEFT JOIN inventory i ON i.store_id = r.store_id AND i.phone_id = r.phone_id
        WHERE  r.run_id = ? AND r.store_id = ?
        ORDER  BY r.score DESC
        """,
        conn,
        params=(run_id, store_id),
    )

    sales = pd.read_sql_query(
        """
        SELECT sh.phone_id, sh.week_start_date, sh.units_sold,
               p.brand, p.model_name
        FROM   sales_history sh
        JOIN   phones p ON sh.phone_id = p.phone_id
        WHERE  sh.store_id = ?
        ORDER  BY sh.week_start_date
        """,
        conn,
        params=(store_id,),
    )

    return {"store": store, "recs": recs, "sales": sales}


def render_store_detail(conn: sqlite3.Connection, store_id: int, run_id: int) -> None:
    data = _load_store_data(conn, store_id, run_id)
    store = data["store"]
    recs = data["recs"]
    sales = data["sales"]

    st.title(f"🏪 {store['store_name']}")
    st.caption(
        f"{store['city']} · {store['tier']} · {store['size_sqft']:,} sqft · "
        f"~{store['monthly_footfall']:,} visitors/month"
    )

    st.divider()

    if recs.empty:
        st.warning("No recommendations found for this store in the selected run.")
        return

    # ── summary metrics ───────────────────────────────────────────────────────
    funded = recs[recs["budget_allocated"] == 1]
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Models to Order", int((funded["action_type"] == "order").sum()))
    col2.metric(
        "Total Reorder Units",
        int(funded[funded["action_type"] == "order"]["reorder_units"].sum()),
    )
    col3.metric(
        "Projected Margin",
        f"₹{funded['projected_margin_inr'].sum():,.0f}",
    )
    at_risk = int((
        (recs["units_on_hand"].fillna(0) < 3)
        & (recs["action_type"] == "order")
    ).sum())
    col4.metric(
        "Stockout Risk (< 3 units)",
        at_risk,
        delta_color="inverse" if at_risk > 0 else "off",
    )

    st.divider()

    # ── recommendation table ──────────────────────────────────────────────────
    st.subheader("Recommendations")

    display = recs.copy()
    display["phone"] = display["brand"] + " " + display["model_name"]
    display["on_hand"] = display["units_on_hand"].fillna(0).astype(int)

    cols_to_show = [
        "phone", "price_tier", "on_hand", "reorder_units",
        "action_type", "projected_margin_inr", "score", "budget_allocated",
    ]
    st.dataframe(
        display[cols_to_show].rename(columns={
            "phone": "Phone",
            "price_tier": "Tier",
            "on_hand": "On Hand",
            "reorder_units": "Reorder",
            "action_type": "Action",
            "projected_margin_inr": "Margin (₹)",
            "score": "Score",
            "budget_allocated": "Funded",
        }).reset_index(drop=True),
        use_container_width=True,
        height=400,
        hide_index=True,
    )

    st.divider()

    # ── sales trends for top 8 phones ─────────────────────────────────────────
    st.subheader("Sales Trends — Top 8 Models")
    if not sales.empty:
        top_phones = (
            sales.groupby("phone_id")["units_sold"].sum().nlargest(8).index.tolist()
        )
        trend_data = sales[sales["phone_id"].isin(top_phones)].copy()
        trend_data["phone_label"] = trend_data["brand"] + " " + trend_data["model_name"]

        fig = px.line(
            trend_data,
            x="week_start_date",
            y="units_sold",
            color="phone_label",
            labels={
                "units_sold": "Units Sold",
                "week_start_date": "Week",
                "phone_label": "Phone",
            },
            markers=True,
        )
        fig.update_layout(height=400, margin=dict(t=10, b=10, l=10, r=10))
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No sales history available for this store.")
