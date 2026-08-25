"""
engine/pipeline.py
------------------
Orchestrates the full weekly planning pipeline.

Call run_weekly_plan() to produce a complete set of recommendations,
persist them to the database, and get back a run_id.

Usage:
    from engine.pipeline import run_weekly_plan
    run_id = run_weekly_plan("db/mobimart.db", "2025-12-29")
"""

from __future__ import annotations

import sys
import os

# ensure project root is on path when run directly
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.schema import get_connection
from engine.forecaster import compute_all_forecasts
from engine.recommender import generate_recommendations
from engine.eol_handler import classify_eol_phones, apply_eol_rules
from engine.budget import enforce_budget
from engine.baseline import compute_baseline, compare_to_baseline
from engine.output import (
    load_sales_history,
    load_inventory,
    load_phones,
    persist_run,
)
from engine.scorecard import compute_scorecard, persist_scorecard

BUDGET_INR = 40_000_000.0   # ₹4 crore


def run_weekly_plan(
    db_path: str = "db/mobimart.db",
    week_start_date: str | None = None,
    budget_inr: float = BUDGET_INR,
    mode: str = "auto",
    scenario_params: dict | None = None,
) -> int:
    """
    Full planning pipeline.

    Steps
    -----
    1. Load 12 weeks of sales history, current inventory, phone catalog
    2. Compute WMA-based forecasts for every (store, phone) pair
    3. Generate raw stock recommendations scored by financial value
    4. Classify EOL phones (hold / transfer / markdown)
    5. Apply EOL rules to override/add recommendation rows
    6. Enforce ₹4 crore budget (greedy, highest-score-first)
    7. Compute naive baseline and compare margins
    8. Persist everything to the database

    Parameters
    ----------
    db_path          : path to SQLite database
    week_start_date  : ISO date string (Monday).  Defaults to the latest
                       week in sales_history + 7 days.
    budget_inr       : total weekly spend cap
    mode             : 'auto' (normal run) or 'simulation'
    scenario_params  : dict of overrides used during simulation (stored as JSON)

    Returns
    -------
    run_id : integer primary key of the new plan_runs row
    """
    conn = get_connection(db_path)

    # ── 1. Load data ──────────────────────────────────────────────────────────
    print("[pipeline] Loading data...")
    sales = load_sales_history(conn, weeks_back=12)
    inventory = load_inventory(conn)
    phones = load_phones(conn)

    # Apply scenario overrides (e.g. mark a phone as EOL)
    if scenario_params:
        phones = _apply_scenario(phones, scenario_params)

    if week_start_date is None:
        latest = sales["week_start_date"].max()
        from datetime import date, timedelta
        week_start_date = (
            date.fromisoformat(latest) + timedelta(weeks=1)
        ).isoformat()

    print(f"[pipeline] Planning week: {week_start_date}")

    # ── 2. Forecast ───────────────────────────────────────────────────────────
    print("[pipeline] Computing forecasts...")
    forecasts = compute_all_forecasts(sales, as_of_date=week_start_date)

    # ── 3. Raw recommendations ────────────────────────────────────────────────
    print("[pipeline] Generating recommendations...")
    raw_recs = generate_recommendations(forecasts, inventory, phones, week_start_date)

    # ── 4 & 5. EOL classification + rule application ──────────────────────────
    print("[pipeline] Classifying EOL phones...")
    eol_classes = classify_eol_phones(phones, sales, inventory, week_start_date)
    recs = apply_eol_rules(raw_recs, eol_classes, inventory)

    # ── 6. Budget enforcement ─────────────────────────────────────────────────
    print("[pipeline] Enforcing budget...")
    recs = enforce_budget(recs, phones, budget_inr)

    # ── 7. Baseline comparison ────────────────────────────────────────────────
    print("[pipeline] Computing baseline comparison...")
    baseline = compute_baseline(sales, phones, week_start_date, budget_inr)
    comparison = compare_to_baseline(recs, baseline, phones)
    print(
        f"[pipeline] Engine margin: ₹{comparison.engine_projected_margin_inr:,.0f}  |  "
        f"Baseline margin: ₹{comparison.baseline_projected_margin_inr:,.0f}  |  "
        f"Improvement: {comparison.margin_improvement_pct:+.1f}%"
    )

    # ── 8. Persist ────────────────────────────────────────────────────────────
    print("[pipeline] Persisting results...")
    run_id = persist_run(
        conn, recs, eol_classes, comparison,
        week_start_date, budget_inr, mode, scenario_params,
    )
    # ── 8. Scorecard ──────────────────────────────────────────────────────────
    print("[pipeline] Computing scorecard...")
    scorecard = compute_scorecard(conn, run_id, budget_inr)
    persist_scorecard(conn, run_id, scorecard)
    for s in scorecard:
        win = "✓" if s.engine_wins else "✗"
        print(f"  [{win}] {s.metric}: engine={s.engine_value}{s.unit}  baseline={s.baseline_value}{s.unit}")

    conn.close()

    print(f"[pipeline] Done. run_id = {run_id}")
    return run_id


# ── scenario helper ───────────────────────────────────────────────────────────

def _apply_scenario(phones: "pd.DataFrame", scenario_params: dict) -> "pd.DataFrame":
    """
    Apply scenario overrides to the phones DataFrame before planning.

    Supported params:
        mark_eol      : list of phone_ids to mark as EOL
        unmark_eol    : list of phone_ids to un-mark as EOL
        new_phone     : dict with keys matching phones columns
                        (added as a new row for the simulation)
    """
    import pandas as pd

    phones = phones.copy()

    for pid in scenario_params.get("mark_eol", []):
        phones.loc[phones["phone_id"] == int(pid), "is_eol"] = 1

    for pid in scenario_params.get("unmark_eol", []):
        phones.loc[phones["phone_id"] == int(pid), "is_eol"] = 0

    if "new_phone" in scenario_params:
        new_row = scenario_params["new_phone"]
        new_df = pd.DataFrame([new_row])
        phones = pd.concat([phones, new_df], ignore_index=True)

    return phones


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run the MobiMart weekly planning pipeline.")
    parser.add_argument("--db", default="db/mobimart.db")
    parser.add_argument("--week", default=None, help="Week start date (YYYY-MM-DD, must be Monday)")
    parser.add_argument("--budget", type=float, default=BUDGET_INR)
    args = parser.parse_args()

    run_id = run_weekly_plan(
        db_path=args.db,
        week_start_date=args.week,
        budget_inr=args.budget,
    )
    print(f"Plan run_id: {run_id}")
