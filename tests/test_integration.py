"""
tests/test_integration.py
--------------------------
End-to-end integration tests for the full planning pipeline.
"""

import pytest
import pandas as pd

from engine.pipeline import run_weekly_plan
from engine.output import get_latest_run_id


class TestFullPipeline:

    def test_pipeline_returns_run_id(self, small_db):
        db_path, conn = small_db
        run_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24")
        assert isinstance(run_id, int)
        assert run_id > 0

    def test_plan_runs_table_populated(self, small_db):
        db_path, conn = small_db
        run_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24")
        df = pd.read_sql_query("SELECT * FROM plan_runs WHERE run_id = ?", conn, params=(run_id,))
        assert len(df) == 1
        assert df.iloc[0]["week_start_date"] == "2025-02-24"

    def test_recommendations_populated(self, small_db):
        db_path, conn = small_db
        run_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24")
        df = pd.read_sql_query(
            "SELECT * FROM weekly_recommendations WHERE run_id = ?", conn, params=(run_id,)
        )
        assert len(df) > 0

    def test_budget_never_exceeded(self, small_db):
        """Core property: allocated spend must not exceed budget."""
        db_path, conn = small_db
        budget = 500_000.0
        run_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24",
                                 budget_inr=budget)

        recs = pd.read_sql_query(
            """
            SELECT r.reorder_units, p.cost_inr
            FROM   weekly_recommendations r
            JOIN   phones p ON r.phone_id = p.phone_id
            WHERE  r.run_id = ? AND r.budget_allocated = 1 AND r.action_type = 'order'
            """,
            conn,
            params=(run_id,),
        )
        total_spend = (recs["reorder_units"] * recs["cost_inr"]).sum()
        assert total_spend <= budget + 1.0, (
            f"Budget exceeded: ₹{total_spend:,.0f} > ₹{budget:,.0f}"
        )

    def test_baseline_comparison_persisted(self, small_db):
        db_path, conn = small_db
        run_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24")
        df = pd.read_sql_query(
            "SELECT * FROM baseline_comparison WHERE run_id = ?", conn, params=(run_id,)
        )
        assert len(df) == 1

    def test_eol_phones_classified(self, small_db):
        """EOL phone in fixture should appear in eol_classifications."""
        db_path, conn = small_db
        run_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24")
        df = pd.read_sql_query(
            "SELECT * FROM eol_classifications WHERE run_id = ?", conn, params=(run_id,)
        )
        # phone_id=4 is EOL in the fixture
        assert 4 in df["phone_id"].values

    def test_simulation_does_not_overwrite_auto_run(self, small_db):
        """Simulation must use run_mode='simulation', not touch auto runs."""
        db_path, conn = small_db
        auto_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24", mode="auto")
        sim_id = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24",
                                 mode="simulation",
                                 scenario_params={"mark_eol": [1]})

        # Auto run is untouched
        auto_row = pd.read_sql_query(
            "SELECT run_mode FROM plan_runs WHERE run_id = ?", conn, params=(auto_id,)
        ).iloc[0]
        assert auto_row["run_mode"] == "auto"

        # Simulation has its own row
        sim_row = pd.read_sql_query(
            "SELECT run_mode FROM plan_runs WHERE run_id = ?", conn, params=(sim_id,)
        ).iloc[0]
        assert sim_row["run_mode"] == "simulation"

    def test_get_latest_run_id(self, small_db):
        db_path, conn = small_db
        run_id1 = run_weekly_plan(db_path=db_path, week_start_date="2025-02-24")
        latest = get_latest_run_id(conn, mode="auto")
        assert latest == run_id1
