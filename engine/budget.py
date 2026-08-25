"""
engine/budget.py
----------------
Enforces the ₹4 crore weekly inventory budget.

Strategy: greedy selection by descending financial score.
  1. Sort all recommendations by score (highest first).
  2. Allocate each one if it fits in the remaining budget.
  3. If an item does not fully fit, give it as many units as the
     remaining budget can afford (partial allocation).
  4. Mark everything else budget_allocated = 0.

This gives the maximum financial return per rupee spent.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd


BUDGET_INR = 40_000_000.0   # ₹4 crore


# ── data class ────────────────────────────────────────────────────────────────

@dataclass
class BudgetSummary:
    total_budget_inr: float
    allocated_inr: float
    remaining_inr: float
    utilization_pct: float
    by_tier: dict[str, float]     # price_tier → allocated ₹
    by_store: dict[int, float]    # store_id   → allocated ₹
    units_dropped_count: int      # recommendations cut due to budget


# ── main function ─────────────────────────────────────────────────────────────

def enforce_budget(
    recommendations: pd.DataFrame,
    phones: pd.DataFrame,
    budget_inr: float = BUDGET_INR,
) -> pd.DataFrame:
    """
    Greedy budget enforcement.

    Parameters
    ----------
    recommendations : output of recommender / eol_handler pipeline
                      must have: phone_id, reorder_units, score
    phones          : phone catalog with cost_inr
    budget_inr      : total weekly spend cap (default ₹4 crore)

    Returns
    -------
    Same DataFrame with two columns added / updated:
        budget_allocated  (1 = funded, 0 = cut)
        reorder_units     (may be reduced for partial allocations)

    Invariant: sum of (reorder_units × cost_inr) for budget_allocated==1
               is always <= budget_inr.
    """
    budget_inr = max(1_000.0, min(float(budget_inr), 1_000_000_000.0))

    cost_map = phones.set_index("phone_id")["cost_inr"].to_dict()

    recs = recommendations.copy()
    recs["budget_allocated"] = 0

    # Only orders consume budget; holds/transfers/markdowns are free
    order_mask = recs["reorder_units"] > 0
    non_orders = recs[~order_mask].copy()
    non_orders["budget_allocated"] = 0    # transfers / holds cost nothing
    orders = recs[order_mask].copy()

    if orders.empty:
        recs["budget_allocated"] = recs["reorder_units"].apply(lambda u: 1 if u == 0 else 0)
        return recs

    # Sort by score descending (greedy priority)
    orders = orders.sort_values("score", ascending=False).reset_index(drop=True)

    running_total = 0.0
    for idx in orders.index:
        pid = int(orders.at[idx, "phone_id"])
        units = int(orders.at[idx, "reorder_units"])
        cost = float(cost_map.get(pid, 0.0))
        item_cost = units * cost

        if running_total + item_cost <= budget_inr:
            # Full allocation
            orders.at[idx, "budget_allocated"] = 1
            running_total += item_cost
        else:
            # Try partial allocation
            remaining_budget = budget_inr - running_total
            affordable_units = math.floor(remaining_budget / cost) if cost > 0 else 0
            if affordable_units > 0:
                orders.at[idx, "reorder_units"] = affordable_units
                orders.at[idx, "budget_allocated"] = 1
                running_total += affordable_units * cost
            else:
                orders.at[idx, "budget_allocated"] = 0

        # Once budget is exhausted no point continuing
        if running_total >= budget_inr:
            break

    result = pd.concat([orders, non_orders], ignore_index=True)
    return result


# ── summary function ──────────────────────────────────────────────────────────

def compute_budget_utilization(
    recommendations: pd.DataFrame,
    phones: pd.DataFrame,
    budget_inr: float = BUDGET_INR,
) -> BudgetSummary:
    """
    Compute a breakdown of budget usage after enforce_budget() has been called.

    Parameters
    ----------
    recommendations : output of enforce_budget() (has budget_allocated col)
    phones          : phone catalog with cost_inr, price_tier
    budget_inr      : the cap that was used

    Returns
    -------
    BudgetSummary dataclass with chain-wide and per-tier/per-store breakdowns.
    """
    phones_lookup = phones.set_index("phone_id")[["cost_inr", "price_tier"]]

    allocated = recommendations[recommendations["budget_allocated"] == 1].copy()
    dropped_count = int(
        (
            (recommendations["budget_allocated"] == 0)
            & (recommendations["reorder_units"] > 0)
        ).sum()
    )

    if allocated.empty:
        return BudgetSummary(
            total_budget_inr=budget_inr,
            allocated_inr=0.0,
            remaining_inr=budget_inr,
            utilization_pct=0.0,
            by_tier={},
            by_store={},
            units_dropped_count=dropped_count,
        )

    allocated = allocated.merge(
        phones_lookup.reset_index(), on="phone_id", how="left"
    )
    allocated["spend"] = allocated["reorder_units"] * allocated["cost_inr"]

    total_allocated = float(allocated["spend"].sum())

    by_tier = (
        allocated.groupby("price_tier")["spend"].sum().round(2).to_dict()
    )
    by_store = (
        allocated.groupby("store_id")["spend"].sum().round(2).to_dict()
    )
    by_store = {int(k): v for k, v in by_store.items()}

    return BudgetSummary(
        total_budget_inr=budget_inr,
        allocated_inr=round(total_allocated, 2),
        remaining_inr=round(budget_inr - total_allocated, 2),
        utilization_pct=round(total_allocated / budget_inr * 100, 2),
        by_tier=by_tier,
        by_store=by_store,
        units_dropped_count=dropped_count,
    )
