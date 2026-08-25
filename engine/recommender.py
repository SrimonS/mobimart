"""
engine/recommender.py
---------------------
Core recommendation engine.

Takes forecasts + current inventory + phone catalog and produces a
ranked list of "how much stock to order for each store-phone pair"
with a financial score justifying each decision.

The score drives budget prioritisation: higher score = higher priority.
"""

from __future__ import annotations

import pandas as pd
import numpy as np


# ── scoring constants ─────────────────────────────────────────────────────────

TARGET_COVER_DAYS = 14   # ideal days of stock on hand
MAX_VELOCITY_WEIGHT = 2.0


# ── helpers ───────────────────────────────────────────────────────────────────

def _days_of_cover(current_stock: float, weekly_demand: float) -> float:
    """How many days does current stock last given forecast demand?"""
    if weekly_demand <= 0:
        return 999.0   # effectively infinite cover
    return (current_stock / weekly_demand) * 7.0


def _category_avg_units(forecasts: pd.DataFrame, phones: pd.DataFrame) -> dict[str, float]:
    """
    Average predicted_units per price_tier across all stores.
    Used to normalise velocity weight.
    """
    merged = forecasts.merge(
        phones[["phone_id", "price_tier"]], on="phone_id", how="left"
    )
    avgs = (
        merged.groupby("price_tier")["predicted_units"]
        .mean()
        .to_dict()
    )
    # fallback so we never divide by zero
    for tier in ["budget", "mid", "premium", "flagship"]:
        avgs.setdefault(tier, 1.0)
        if avgs[tier] <= 0:
            avgs[tier] = 1.0
    return avgs


# ── main function ─────────────────────────────────────────────────────────────

def generate_recommendations(
    forecasts: pd.DataFrame,
    inventory: pd.DataFrame,
    phones: pd.DataFrame,
    as_of_date: str,
) -> pd.DataFrame:
    """
    Convert forecasts into raw stock-order recommendations.

    Parameters
    ----------
    forecasts  : output of engine.forecaster.compute_all_forecasts()
                 columns: store_id, phone_id, predicted_units, confidence, …
    inventory  : current on-hand stock
                 columns: store_id, phone_id, units_on_hand
    phones     : phone catalog
                 columns: phone_id, price_tier, mrp_inr, cost_inr, is_eol
    as_of_date : planning week start date (ISO string)

    Returns
    -------
    DataFrame with columns:
        store_id, phone_id, recommended_units, reorder_units,
        projected_revenue_inr, projected_margin_inr, score,
        action_type, rationale
    """
    # Merge forecasts with inventory (left join so every forecast pair is kept)
    merged = forecasts.merge(
        inventory[["store_id", "phone_id", "units_on_hand"]],
        on=["store_id", "phone_id"],
        how="left",
    ).merge(
        phones[["phone_id", "price_tier", "mrp_inr", "cost_inr", "is_eol"]],
        on="phone_id",
        how="left",
    )

    merged["units_on_hand"] = merged["units_on_hand"].fillna(0).astype(float)
    merged["is_eol"] = merged["is_eol"].fillna(0).astype(int)

    cat_avg = _category_avg_units(forecasts, phones)

    records = []
    for _, row in merged.iterrows():
        sid = int(row["store_id"])
        pid = int(row["phone_id"])
        predicted = float(row["predicted_units"])
        confidence = float(row["confidence"])
        stock = float(row["units_on_hand"])
        mrp = float(row["mrp_inr"])
        cost = float(row["cost_inr"])
        tier = str(row["price_tier"])
        is_eol = int(row["is_eol"])

        # Skip if model could not forecast (zero confidence, zero demand)
        if confidence == 0.0 and predicted == 0.0:
            records.append(_make_hold_rec(sid, pid, rationale="insufficient_history"))
            continue

        cover = _days_of_cover(stock, predicted)

        # How many units do we need to bring stock up to TARGET_COVER_DAYS?
        target_units = (predicted / 7.0) * TARGET_COVER_DAYS
        reorder = max(0, int(np.ceil(target_units - stock)))

        if reorder == 0:
            records.append(_make_hold_rec(
                sid, pid,
                rationale=f"adequate_stock_{int(cover)}d_cover",
            ))
            continue

        # Projected financial impact
        projected_revenue = round(predicted * mrp, 2)
        projected_margin = round(predicted * (mrp - cost), 2)
        reorder_cost = reorder * cost

        if reorder_cost <= 0:
            records.append(_make_hold_rec(sid, pid, rationale="zero_reorder_cost"))
            continue

        # Composite score (see design doc)
        roi = projected_margin / reorder_cost
        velocity_weight = min(predicted / cat_avg.get(tier, 1.0), MAX_VELOCITY_WEIGHT)
        stockout_risk = max(0.0, 1.0 - cover / TARGET_COVER_DAYS)
        score = roi * velocity_weight * (1.0 + stockout_risk)

        records.append({
            "store_id": sid,
            "phone_id": pid,
            "recommended_units": int(target_units),
            "reorder_units": reorder,
            "projected_revenue_inr": projected_revenue,
            "projected_margin_inr": projected_margin,
            "score": round(score, 6),
            "action_type": "order",
            "rationale": f"reorder_{reorder}u_cover_{int(cover)}d",
        })

    df = pd.DataFrame(records)
    if df.empty:
        return _empty_recommendations_df()

    return df.sort_values("score", ascending=False).reset_index(drop=True)


def _make_hold_rec(store_id: int, phone_id: int, rationale: str = "hold") -> dict:
    return {
        "store_id": store_id,
        "phone_id": phone_id,
        "recommended_units": 0,
        "reorder_units": 0,
        "projected_revenue_inr": 0.0,
        "projected_margin_inr": 0.0,
        "score": 0.0,
        "action_type": "hold",
        "rationale": rationale,
    }


def _empty_recommendations_df() -> pd.DataFrame:
    return pd.DataFrame(columns=[
        "store_id", "phone_id", "recommended_units", "reorder_units",
        "projected_revenue_inr", "projected_margin_inr", "score",
        "action_type", "rationale",
    ])
