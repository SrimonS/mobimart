"""
engine/baseline.py
------------------
Implements the naive baseline: "order the same amount we sold last month".

Why does this exist?
  The assignment requires us to *prove* our smarter engine performs better.
  This simple rule is the benchmark. If our engine can't beat it, something
  is wrong with the engine, not the baseline.

Comparison metric: projected gross margin (₹).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd


# ── data class ────────────────────────────────────────────────────────────────

@dataclass
class ComparisonResult:
    engine_total_cost_inr: float
    baseline_total_cost_inr: float
    engine_projected_revenue_inr: float
    baseline_projected_revenue_inr: float
    engine_projected_margin_inr: float
    baseline_projected_margin_inr: float
    margin_improvement_pct: float      # positive = engine wins
    units_reallocated: int             # units engine moved differently
    stores_improved: int               # stores that get better coverage


# ── baseline recommender ──────────────────────────────────────────────────────

def compute_baseline(
    sales_history: pd.DataFrame,
    phones: pd.DataFrame,
    as_of_date: str,
    budget_inr: float = 40_000_000.0,
) -> pd.DataFrame:
    """
    Naive baseline: for each (store, phone), recommend the average weekly
    units sold in the 4 weeks before as_of_date.  Then scale the whole
    set down proportionally if total cost exceeds budget_inr.

    Parameters
    ----------
    sales_history : full history (store_id, phone_id, week_start_date, units_sold)
    phones        : catalog with phone_id, mrp_inr, cost_inr
    as_of_date    : planning week start (ISO string)
    budget_inr    : weekly spend cap

    Returns
    -------
    DataFrame with same columns as engine recommendations so they can be
    compared directly.
    """
    all_dates = sorted(
        sales_history[sales_history["week_start_date"] < as_of_date]["week_start_date"].unique()
    )
    if len(all_dates) < 4:
        # Not enough history; return empty baseline
        return pd.DataFrame(columns=[
            "store_id", "phone_id", "recommended_units", "reorder_units",
            "projected_revenue_inr", "projected_margin_inr", "score",
            "action_type", "rationale", "budget_allocated",
        ])

    last_4_weeks = all_dates[-4:]
    recent = sales_history[sales_history["week_start_date"].isin(last_4_weeks)]

    avg_weekly = (
        recent.groupby(["store_id", "phone_id"])["units_sold"]
        .mean()
        .reset_index()
        .rename(columns={"units_sold": "avg_units"})
    )

    # Round and clip to non-negative integers
    avg_weekly["recommended_units"] = (
        avg_weekly["avg_units"].clip(lower=0).round().astype(int)
    )
    avg_weekly = avg_weekly[avg_weekly["recommended_units"] > 0]

    # Merge in financial data
    avg_weekly = avg_weekly.merge(
        phones[["phone_id", "mrp_inr", "cost_inr"]],
        on="phone_id",
        how="left",
    )
    avg_weekly["total_cost"] = avg_weekly["recommended_units"] * avg_weekly["cost_inr"]

    # Scale down if over budget
    total_cost = avg_weekly["total_cost"].sum()
    if total_cost > budget_inr and total_cost > 0:
        scale_factor = budget_inr / total_cost
        avg_weekly["recommended_units"] = (
            (avg_weekly["recommended_units"] * scale_factor)
            .apply(math.floor)
            .clip(lower=0)
            .astype(int)
        )
        avg_weekly = avg_weekly[avg_weekly["recommended_units"] > 0]

    avg_weekly["projected_revenue_inr"] = (
        avg_weekly["recommended_units"] * avg_weekly["mrp_inr"]
    ).round(2)
    avg_weekly["projected_margin_inr"] = (
        avg_weekly["recommended_units"] * (avg_weekly["mrp_inr"] - avg_weekly["cost_inr"])
    ).round(2)

    avg_weekly["reorder_units"] = avg_weekly["recommended_units"]
    avg_weekly["score"] = 0.0
    avg_weekly["action_type"] = "order"
    avg_weekly["rationale"] = "baseline_last_month_avg"
    avg_weekly["budget_allocated"] = 1

    return avg_weekly[[
        "store_id", "phone_id", "recommended_units", "reorder_units",
        "projected_revenue_inr", "projected_margin_inr", "score",
        "action_type", "rationale", "budget_allocated",
    ]].reset_index(drop=True)


# ── comparison ────────────────────────────────────────────────────────────────

def compare_to_baseline(
    recommendations: pd.DataFrame,
    baseline: pd.DataFrame,
    phones: pd.DataFrame,
) -> ComparisonResult:
    """
    Compare the engine's recommendations against the baseline.

    Only budget_allocated == 1 rows are compared (both sides).

    Returns ComparisonResult with margin improvement %, units reallocated,
    and stores improved.
    """
    eng = recommendations[recommendations["budget_allocated"] == 1]
    bas = baseline[baseline["budget_allocated"] == 1]

    cost_map = phones.set_index("phone_id")["cost_inr"].to_dict()

    def _total_cost(df: pd.DataFrame) -> float:
        if df.empty:
            return 0.0
        return float(
            (df["reorder_units"] * df["phone_id"].map(cost_map)).sum()
        )

    def _total_revenue(df: pd.DataFrame) -> float:
        return float(df["projected_revenue_inr"].sum()) if not df.empty else 0.0

    def _total_margin(df: pd.DataFrame) -> float:
        return float(df["projected_margin_inr"].sum()) if not df.empty else 0.0

    eng_cost = _total_cost(eng)
    bas_cost = _total_cost(bas)
    eng_rev = _total_revenue(eng)
    bas_rev = _total_revenue(bas)
    eng_margin = _total_margin(eng)
    bas_margin = _total_margin(bas)

    if bas_margin > 0:
        margin_improvement_pct = round((eng_margin - bas_margin) / bas_margin * 100, 2)
    else:
        margin_improvement_pct = 0.0

    # Units reallocated: sum of absolute difference per (store, phone)
    eng_pivot = eng.groupby(["store_id", "phone_id"])["reorder_units"].sum()
    bas_pivot = bas.groupby(["store_id", "phone_id"])["reorder_units"].sum()
    all_index = eng_pivot.index.union(bas_pivot.index)
    eng_aligned = eng_pivot.reindex(all_index, fill_value=0)
    bas_aligned = bas_pivot.reindex(all_index, fill_value=0)
    units_reallocated = int((eng_aligned - bas_aligned).abs().sum())

    # Stores improved: stores where engine margin > baseline margin
    eng_store_margin = eng.groupby("store_id")["projected_margin_inr"].sum()
    bas_store_margin = bas.groupby("store_id")["projected_margin_inr"].sum()
    all_stores = eng_store_margin.index.union(bas_store_margin.index)
    eng_s = eng_store_margin.reindex(all_stores, fill_value=0)
    bas_s = bas_store_margin.reindex(all_stores, fill_value=0)
    stores_improved = int((eng_s > bas_s).sum())

    return ComparisonResult(
        engine_total_cost_inr=round(eng_cost, 2),
        baseline_total_cost_inr=round(bas_cost, 2),
        engine_projected_revenue_inr=round(eng_rev, 2),
        baseline_projected_revenue_inr=round(bas_rev, 2),
        engine_projected_margin_inr=round(eng_margin, 2),
        baseline_projected_margin_inr=round(bas_margin, 2),
        margin_improvement_pct=margin_improvement_pct,
        units_reallocated=units_reallocated,
        stores_improved=stores_improved,
    )
