"""
engine/eol_handler.py
---------------------
Classifies end-of-life (EOL) phones and modifies recommendations accordingly.

Three possible actions:
  hold     – still selling OK, just stop ordering new stock
  transfer – selling well at some stores but not others; move stock around
  markdown – declining everywhere; cut the price to sell remaining units fast
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# ── data class ────────────────────────────────────────────────────────────────

@dataclass
class EOLClassification:
    phone_id: int
    phone_name: str
    eol_action: str                  # 'hold' | 'transfer' | 'markdown'
    weeks_since_peak: int
    sales_decline_pct: float         # % drop from 3-month rolling peak
    capital_at_risk_inr: float
    recommended_markdown_pct: float  # 0.0 unless action == 'markdown'


# ── classification ────────────────────────────────────────────────────────────

def classify_eol_phones(
    phones: pd.DataFrame,
    sales_history: pd.DataFrame,
    inventory: pd.DataFrame,
    as_of_date: str,
) -> pd.DataFrame:
    """
    Classify each EOL phone into hold / transfer / markdown.

    Parameters
    ----------
    phones        : phone catalog (needs phone_id, is_eol, model_name, cost_inr)
    sales_history : full history (store_id, phone_id, week_start_date, units_sold)
    inventory     : current stock (store_id, phone_id, units_on_hand)
    as_of_date    : ISO date string (planning week start)

    Returns
    -------
    DataFrame with one row per EOL phone:
        phone_id, phone_name, eol_action, weeks_since_peak,
        sales_decline_pct, capital_at_risk_inr, recommended_markdown_pct
    """
    eol_phones = phones[phones["is_eol"] == 1].copy()
    if eol_phones.empty:
        return pd.DataFrame(columns=[
            "phone_id", "phone_name", "eol_action", "weeks_since_peak",
            "sales_decline_pct", "capital_at_risk_inr", "recommended_markdown_pct",
        ])

    # Only look at history before as_of_date
    hist = sales_history[sales_history["week_start_date"] < as_of_date].copy()

    # Compute capital at risk per phone (chain-wide)
    cap_risk = (
        inventory.merge(phones[["phone_id", "cost_inr"]], on="phone_id")
        .assign(value=lambda df: df["units_on_hand"] * df["cost_inr"])
        .groupby("phone_id")["value"]
        .sum()
        .to_dict()
    )

    results = []
    all_dates = sorted(hist["week_start_date"].unique())
    n_weeks = len(all_dates)

    for _, phone_row in eol_phones.iterrows():
        pid = int(phone_row["phone_id"])
        pname = str(phone_row["model_name"])
        cost = float(phone_row["cost_inr"])
        capital_at_risk = float(cap_risk.get(pid, 0.0))

        phone_sales = hist[hist["phone_id"] == pid].copy()

        # --- decline metric ---
        if phone_sales.empty or n_weeks < 4:
            # no history → treat as hold
            results.append({
                "phone_id": pid,
                "phone_name": pname,
                "eol_action": "hold",
                "weeks_since_peak": 0,
                "sales_decline_pct": 0.0,
                "capital_at_risk_inr": capital_at_risk,
                "recommended_markdown_pct": 0.0,
            })
            continue

        # Chain-wide weekly totals
        weekly_chain = (
            phone_sales.groupby("week_start_date")["units_sold"].sum()
            .reindex(all_dates, fill_value=0)
        )

        # Recent 4-week sales vs peak 4-week window in last 12 weeks
        recent_4w = weekly_chain.iloc[-4:].sum()
        lookback = min(n_weeks, 12)
        rolling_4w = [
            weekly_chain.iloc[i : i + 4].sum()
            for i in range(max(0, n_weeks - lookback), n_weeks - 3)
        ]
        peak_4w = max(rolling_4w) if rolling_4w else recent_4w

        if peak_4w > 0:
            decline_pct = max(0.0, (peak_4w - recent_4w) / peak_4w)
        else:
            decline_pct = 0.0

        # Weeks since peak
        peak_idx = int(np.argmax(rolling_4w)) if rolling_4w else 0
        weeks_since_peak = max(0, (n_weeks - 3) - peak_idx)

        # --- transfer signal: high store-level variance? ---
        store_totals = (
            phone_sales[phone_sales["week_start_date"].isin(all_dates[-4:])]
            .groupby("store_id")["units_sold"]
            .sum()
        )
        if len(store_totals) > 1 and store_totals.mean() > 0:
            cv = store_totals.std() / store_totals.mean()  # coefficient of variation
        else:
            cv = 0.0

        # --- classification rules ---
        if capital_at_risk == 0:
            action = "hold"
            markdown_pct = 0.0
        elif decline_pct < 0.40:
            action = "hold"
            markdown_pct = 0.0
        elif cv > 0.5:
            action = "transfer"
            markdown_pct = 0.0
        else:
            action = "markdown"
            # Markdown depth scales with decline severity, capped 10–50%
            markdown_pct = round(min(0.50, max(0.10, decline_pct * 0.60)), 2)

        results.append({
            "phone_id": pid,
            "phone_name": pname,
            "eol_action": action,
            "weeks_since_peak": int(weeks_since_peak),
            "sales_decline_pct": round(decline_pct, 4),
            "capital_at_risk_inr": round(capital_at_risk, 2),
            "recommended_markdown_pct": markdown_pct,
        })

    return pd.DataFrame(results)


# ── rule application ──────────────────────────────────────────────────────────

def apply_eol_rules(
    recommendations: pd.DataFrame,
    eol_classifications: pd.DataFrame,
    inventory: pd.DataFrame,
) -> pd.DataFrame:
    """
    Override recommendations for EOL phones based on their classification.

    Rules:
    - hold     → reorder_units = 0, action_type = 'hold'
    - transfer → generate transfer_in / transfer_out rows; reorder_units = 0
    - markdown → reorder_units = 0, action_type = 'markdown'

    Transfer logic: moves stock from lowest-selling stores to highest-selling
    stores so capital is not wasted sitting in the wrong location.

    Returns a modified copy of recommendations.
    """
    if eol_classifications.empty:
        return recommendations.copy()

    recs = recommendations.copy()

    # Build quick lookup: phone_id → eol_action / markdown_pct
    eol_map = eol_classifications.set_index("phone_id")[
        ["eol_action", "recommended_markdown_pct"]
    ].to_dict("index")

    transfer_rows = []

    for pid, info in eol_map.items():
        action = info["eol_action"]
        mask = recs["phone_id"] == pid

        if action == "hold":
            recs.loc[mask, "reorder_units"] = 0
            recs.loc[mask, "action_type"] = "hold"
            recs.loc[mask, "score"] = 0.0
            recs.loc[mask, "rationale"] = "eol_hold"

        elif action == "markdown":
            recs.loc[mask, "reorder_units"] = 0
            recs.loc[mask, "action_type"] = "markdown"
            recs.loc[mask, "score"] = 0.0
            recs.loc[mask, "rationale"] = (
                f"eol_markdown_{int(info['recommended_markdown_pct']*100)}pct"
            )

        elif action == "transfer":
            # Cancel normal orders for this phone
            recs.loc[mask, "reorder_units"] = 0
            recs.loc[mask, "action_type"] = "hold"
            recs.loc[mask, "score"] = 0.0
            recs.loc[mask, "rationale"] = "eol_transfer_pending"

            # Build transfer pairs
            phone_inv = inventory[inventory["phone_id"] == pid][
                ["store_id", "units_on_hand"]
            ].copy()
            if phone_inv.empty:
                continue

            phone_inv = phone_inv.sort_values("units_on_hand")
            # stores with most stock → donors
            # stores with least stock → recipients
            n = len(phone_inv)
            donors = phone_inv.tail(max(1, n // 2))
            recipients = phone_inv.head(max(1, n // 2))

            for _, d_row in donors.iterrows():
                for _, r_row in recipients.iterrows():
                    units_to_move = min(
                        int(d_row["units_on_hand"] // 2),  # give up at most half
                        max(0, 3),                          # cap at 3 units/transfer
                    )
                    if units_to_move <= 0:
                        continue
                    transfer_rows.append({
                        "store_id": int(d_row["store_id"]),
                        "phone_id": pid,
                        "recommended_units": units_to_move,
                        "reorder_units": 0,
                        "projected_revenue_inr": 0.0,
                        "projected_margin_inr": 0.0,
                        "score": 0.0,
                        "action_type": "transfer_out",
                        "transfer_to_store_id": int(r_row["store_id"]),
                        "rationale": f"eol_transfer_to_{int(r_row['store_id'])}",
                        "budget_allocated": 0,
                    })
                    transfer_rows.append({
                        "store_id": int(r_row["store_id"]),
                        "phone_id": pid,
                        "recommended_units": units_to_move,
                        "reorder_units": 0,
                        "projected_revenue_inr": 0.0,
                        "projected_margin_inr": 0.0,
                        "score": 0.0,
                        "action_type": "transfer_in",
                        "transfer_to_store_id": None,
                        "rationale": f"eol_transfer_from_{int(d_row['store_id'])}",
                        "budget_allocated": 0,
                    })

    if transfer_rows:
        transfer_df = pd.DataFrame(transfer_rows)
        recs = pd.concat([recs, transfer_df], ignore_index=True)

    # Ensure transfer_to_store_id column exists (may be absent in recs)
    if "transfer_to_store_id" not in recs.columns:
        recs["transfer_to_store_id"] = None

    return recs.reset_index(drop=True)
