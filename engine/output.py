"""
engine/output.py
----------------
Persists a completed planning run to the SQLite database and provides
helper functions to load data for the dashboard and engine pipeline.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pandas as pd

from engine.baseline import ComparisonResult


# ── loaders ───────────────────────────────────────────────────────────────────

def load_sales_history(
    conn: sqlite3.Connection,
    weeks_back: int = 12,
) -> pd.DataFrame:
    """Load the most recent `weeks_back` weeks of sales history."""
    query = """
        SELECT store_id, phone_id, week_start_date, units_sold, revenue_inr
        FROM   sales_history
        WHERE  week_start_date >= (
            SELECT date(MAX(week_start_date), ? || ' days')
            FROM   sales_history
        )
        ORDER BY week_start_date
    """
    days_back = -(weeks_back * 7)
    return pd.read_sql_query(query, conn, params=(str(days_back),))


def load_inventory(conn: sqlite3.Connection) -> pd.DataFrame:
    """Load current inventory snapshot."""
    return pd.read_sql_query(
        "SELECT store_id, phone_id, units_on_hand, units_in_transit FROM inventory",
        conn,
    )


def load_phones(conn: sqlite3.Connection) -> pd.DataFrame:
    """Load full phone catalog."""
    return pd.read_sql_query("SELECT * FROM phones", conn)


def load_stores(conn: sqlite3.Connection) -> pd.DataFrame:
    """Load store master data."""
    return pd.read_sql_query("SELECT * FROM stores", conn)


# ── persister ─────────────────────────────────────────────────────────────────

def persist_run(
    conn: sqlite3.Connection,
    recommendations: pd.DataFrame,
    eol_classifications: pd.DataFrame,
    comparison: ComparisonResult,
    week_start_date: str,
    budget_inr: float,
    mode: str = "auto",
    scenario_params: dict | None = None,
) -> int:
    """
    Write a completed plan run to the database.

    Returns the new run_id.
    """
    run_date = datetime.now().isoformat(timespec="seconds")
    scenario_json = json.dumps(scenario_params) if scenario_params else None

    allocated_orders = recommendations[recommendations["budget_allocated"] == 1]
    total_units = int(
        allocated_orders[allocated_orders["action_type"] == "order"]["reorder_units"].sum()
    )

    with conn:
        cursor = conn.execute(
            """
            INSERT INTO plan_runs (
                run_date, week_start_date, total_budget_inr,
                allocated_budget_inr, engine_projected_margin_inr,
                baseline_projected_margin_inr, margin_improvement_pct,
                units_recommended, run_mode, scenario_params
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_date,
                week_start_date,
                budget_inr,
                comparison.engine_total_cost_inr,
                comparison.engine_projected_margin_inr,
                comparison.baseline_projected_margin_inr,
                comparison.margin_improvement_pct,
                total_units,
                mode,
                scenario_json,
            ),
        )
        run_id = cursor.lastrowid

        # weekly_recommendations
        if not recommendations.empty:
            recs_to_insert = recommendations.copy()
            recs_to_insert["run_id"] = run_id
            # Ensure all expected columns exist
            for col in ["transfer_to_store_id", "rationale"]:
                if col not in recs_to_insert.columns:
                    recs_to_insert[col] = None

            recs_to_insert = recs_to_insert[[
                "run_id", "store_id", "phone_id",
                "recommended_units", "reorder_units",
                "projected_revenue_inr", "projected_margin_inr",
                "score", "action_type", "transfer_to_store_id",
                "rationale", "budget_allocated",
            ]]
            recs_to_insert.to_sql(
                "weekly_recommendations", conn, if_exists="append", index=False
            )

        # eol_classifications
        if not eol_classifications.empty:
            eol_to_insert = eol_classifications.copy()
            eol_to_insert["run_id"] = run_id
            eol_to_insert = eol_to_insert[[
                "run_id", "phone_id", "eol_action",
                "weeks_since_peak", "sales_decline_pct",
                "capital_at_risk_inr", "recommended_markdown_pct",
            ]]
            eol_to_insert.to_sql(
                "eol_classifications", conn, if_exists="append", index=False
            )

        # baseline_comparison
        conn.execute(
            """
            INSERT INTO baseline_comparison (
                run_id,
                engine_total_cost_inr, baseline_total_cost_inr,
                engine_projected_revenue_inr, baseline_projected_revenue_inr,
                engine_projected_margin_inr, baseline_projected_margin_inr,
                margin_improvement_pct, units_reallocated, stores_improved
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id,
                comparison.engine_total_cost_inr,
                comparison.baseline_total_cost_inr,
                comparison.engine_projected_revenue_inr,
                comparison.baseline_projected_revenue_inr,
                comparison.engine_projected_margin_inr,
                comparison.baseline_projected_margin_inr,
                comparison.margin_improvement_pct,
                comparison.units_reallocated,
                comparison.stores_improved,
            ),
        )

    return run_id


# ── latest run helper ─────────────────────────────────────────────────────────

def get_latest_run_id(conn: sqlite3.Connection, mode: str = "auto") -> int | None:
    """Returns the run_id of the most recent plan run, or None if none exist."""
    cursor = conn.execute(
        "SELECT run_id FROM plan_runs WHERE run_mode = ? ORDER BY run_id DESC LIMIT 1",
        (mode,),
    )
    row = cursor.fetchone()
    return int(row[0]) if row else None
