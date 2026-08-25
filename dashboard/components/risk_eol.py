"""
dashboard/pages/risk_eol.py
----------------------------
Page 3: EOL phone table with capital at risk, recommended actions, filters.
"""

import sqlite3
import pandas as pd
import plotly.express as px
import streamlit as st


def _load_eol_data(conn, run_id: int) -> pd.DataFrame:
    return pd.read_sql_query(
        """
        SELECT e.eol_id, e.phone_id, e.eol_action, e.weeks_since_peak,
               e.sales_decline_pct, e.capital_at_risk_inr,
               e.recommended_markdown_pct,
               p.brand, p.model_name, p.price_tier, p.mrp_inr,
               p.successor_phone_id
        FROM   eol_classifications e
        JOIN   phones p ON e.phone_id = p.phone_id
        WHERE  e.run_id = ?
        ORDER  BY e.capital_at_risk_inr DESC
        """,
        conn,
        params=(run_id,),
    )


def render_risk_eol(conn: sqlite3.Connection, run_id: int) -> None:
    st.title("⚠️ Risk & End-of-Life Phones")
    st.caption(f"Plan run #{run_id}")

    eol = _load_eol_data(conn, run_id)

    if eol.empty:
        st.success("No EOL phones found for this run. All models are active.")
        return

    # ── summary metrics ───────────────────────────────────────────────────────
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("EOL Phones", len(eol))
    col2.metric(
        "Total Capital at Risk",
        f"₹{eol['capital_at_risk_inr'].sum() / 1e5:.1f} L",
    )
    col3.metric("Phones to Markdown", int((eol["eol_action"] == "markdown").sum()))
    col4.metric("Phones to Transfer", int((eol["eol_action"] == "transfer").sum()))

    st.divider()

    # ── filter controls ───────────────────────────────────────────────────────
    col_f1, col_f2 = st.columns(2)
    action_filter = col_f1.multiselect(
        "Filter by Action",
        options=["hold", "transfer", "markdown"],
        default=["hold", "transfer", "markdown"],
    )
    max_risk = float(eol["capital_at_risk_inr"].max() / 1e5) if not eol.empty else 10.0
    min_risk = col_f2.slider(
        "Minimum Capital at Risk (₹ Lakhs)",
        min_value=0.0,
        max_value=max(max_risk, 0.1),
        value=0.0,
        step=0.5,
    )

    filtered = eol[
        (eol["eol_action"].isin(action_filter))
        & (eol["capital_at_risk_inr"] >= min_risk * 1e5)
    ].copy()

    # ── EOL table ─────────────────────────────────────────────────────────────
    st.subheader(f"EOL Phones ({len(filtered)} shown)")

    filtered["phone"] = filtered["brand"] + " " + filtered["model_name"]
    filtered["decline_%"] = (filtered["sales_decline_pct"] * 100).round(1)
    filtered["capital_L"] = (filtered["capital_at_risk_inr"] / 1e5).round(2)
    filtered["markdown_%"] = (filtered["recommended_markdown_pct"] * 100).round(0).astype(int)

    action_icons = {"hold": "🟡 hold", "transfer": "🔵 transfer", "markdown": "🔴 markdown"}
    filtered["Action"] = filtered["eol_action"].map(action_icons)

    st.dataframe(
        filtered[[
            "phone", "price_tier", "Action", "capital_L",
            "decline_%", "weeks_since_peak", "markdown_%",
        ]].rename(columns={
            "phone": "Phone",
            "price_tier": "Tier",
            "capital_L": "Capital at Risk (₹L)",
            "decline_%": "Sales Decline %",
            "weeks_since_peak": "Wks Since Peak",
            "markdown_%": "Markdown %",
        }).reset_index(drop=True),
        use_container_width=True,
        height=350,
        hide_index=True,
    )

    st.divider()

    # ── capital at risk bar chart ──────────────────────────────────────────────
    st.subheader("Capital at Risk by Phone")
    if not filtered.empty:
        fig = px.bar(
            filtered.sort_values("capital_at_risk_inr", ascending=True),
            x="capital_at_risk_inr",
            y="phone",
            color="eol_action",
            orientation="h",
            labels={
                "capital_at_risk_inr": "Capital at Risk (₹)",
                "phone": "",
                "eol_action": "Action",
            },
            color_discrete_map={
                "hold": "#ffc107",
                "transfer": "#17a2b8",
                "markdown": "#dc3545",
            },
        )
        fig.update_layout(
            height=max(250, len(filtered) * 40),
            margin=dict(t=10, b=10, l=10, r=10),
        )
        st.plotly_chart(fig, use_container_width=True)
