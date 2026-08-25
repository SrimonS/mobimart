"""
tests/test_baseline.py
-----------------------
Unit tests for engine/baseline.py
"""

import pytest
import pandas as pd

from engine.baseline import compute_baseline, compare_to_baseline, ComparisonResult


class TestComputeBaseline:

    def test_returns_dataframe(self, sample_sales, sample_phones):
        result = compute_baseline(sample_sales, sample_phones, "2025-03-10")
        assert isinstance(result, pd.DataFrame)

    def test_budget_never_exceeded(self, sample_sales, sample_phones):
        budget = 500_000.0
        result = compute_baseline(sample_sales, sample_phones, "2025-03-10", budget)
        cost_map = sample_phones.set_index("phone_id")["cost_inr"]
        total_cost = (result["reorder_units"] * result["phone_id"].map(cost_map)).sum()
        assert total_cost <= budget + 1.0, (
            f"Baseline cost {total_cost:.2f} exceeded budget {budget:.2f}"
        )

    def test_budget_never_exceeded_tight(self, sample_sales, sample_phones):
        """Even with a very tight budget the constraint must hold."""
        budget = 10_000.0
        result = compute_baseline(sample_sales, sample_phones, "2025-03-10", budget)
        cost_map = sample_phones.set_index("phone_id")["cost_inr"]
        total_cost = (result["reorder_units"] * result["phone_id"].map(cost_map)).sum()
        assert total_cost <= budget + 1.0

    def test_recommended_units_nonnegative(self, sample_sales, sample_phones):
        result = compute_baseline(sample_sales, sample_phones, "2025-03-10")
        assert (result["recommended_units"] >= 0).all()

    def test_has_required_columns(self, sample_sales, sample_phones):
        result = compute_baseline(sample_sales, sample_phones, "2025-03-10")
        required = {"store_id", "phone_id", "recommended_units",
                    "reorder_units", "projected_margin_inr", "budget_allocated"}
        assert required.issubset(set(result.columns))

    def test_insufficient_history_returns_empty(self, sample_phones):
        """If less than 4 weeks of data, return empty DataFrame."""
        tiny_sales = pd.DataFrame([{
            "store_id": 1, "phone_id": 1,
            "week_start_date": "2025-01-06", "units_sold": 3, "revenue_inr": 60000.0,
        }])
        result = compute_baseline(tiny_sales, sample_phones, "2025-01-13")
        assert result.empty


class TestCompareToBaseline:

    def _make_recs(self, phones: pd.DataFrame, multiplier: float = 1.0) -> pd.DataFrame:
        """Simple recommendation set for comparison tests."""
        rows = []
        for _, p in phones.iterrows():
            rows.append({
                "store_id": 1,
                "phone_id": int(p["phone_id"]),
                "reorder_units": 2,
                "recommended_units": 2,
                "projected_revenue_inr": float(p["mrp_inr"]) * 2 * multiplier,
                "projected_margin_inr": (p["mrp_inr"] - p["cost_inr"]) * 2 * multiplier,
                "budget_allocated": 1,
                "action_type": "order",
                "score": 1.0,
                "rationale": "test",
            })
        return pd.DataFrame(rows)

    def test_returns_comparison_result(self, sample_phones):
        engine = self._make_recs(sample_phones, 1.2)
        baseline = self._make_recs(sample_phones, 1.0)
        result = compare_to_baseline(engine, baseline, sample_phones)
        assert isinstance(result, ComparisonResult)

    def test_engine_wins_when_higher_margin(self, sample_phones):
        engine = self._make_recs(sample_phones, 1.5)   # 50% higher margin
        baseline = self._make_recs(sample_phones, 1.0)
        result = compare_to_baseline(engine, baseline, sample_phones)
        assert result.margin_improvement_pct > 0

    def test_no_division_by_zero_when_baseline_zero(self, sample_phones):
        engine = self._make_recs(sample_phones)
        baseline = pd.DataFrame(columns=[
            "store_id", "phone_id", "reorder_units", "recommended_units",
            "projected_revenue_inr", "projected_margin_inr",
            "budget_allocated", "action_type", "score", "rationale",
        ])
        result = compare_to_baseline(engine, baseline, sample_phones)
        assert result.margin_improvement_pct == 0.0

    def test_stores_improved_bounded(self, sample_phones):
        engine = self._make_recs(sample_phones)
        baseline = self._make_recs(sample_phones)
        result = compare_to_baseline(engine, baseline, sample_phones)
        assert 0 <= result.stores_improved <= 25

    def test_units_reallocated_nonnegative(self, sample_phones):
        engine = self._make_recs(sample_phones, 1.2)
        baseline = self._make_recs(sample_phones, 1.0)
        result = compare_to_baseline(engine, baseline, sample_phones)
        assert result.units_reallocated >= 0
