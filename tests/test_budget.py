"""
tests/test_budget.py
--------------------
Unit tests for engine/budget.py

Key invariant: sum of allocated spend NEVER exceeds budget_inr.
"""

import pytest
import pandas as pd
import numpy as np

from engine.budget import enforce_budget, compute_budget_utilization, BudgetSummary


def _make_recs(n: int, seed: int = 0) -> pd.DataFrame:
    """Generate n random order recommendations."""
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "phone_id": rng.integers(1, 6, size=n).tolist(),
        "store_id": rng.integers(1, 4, size=n).tolist(),
        "reorder_units": rng.integers(1, 10, size=n).tolist(),
        "score": rng.uniform(0.1, 5.0, size=n).tolist(),
        "action_type": ["order"] * n,
        "recommended_units": rng.integers(1, 15, size=n).tolist(),
        "projected_revenue_inr": rng.uniform(1000, 50000, size=n).tolist(),
        "projected_margin_inr": rng.uniform(100, 10000, size=n).tolist(),
        "rationale": ["test"] * n,
    })


def _make_phones() -> pd.DataFrame:
    return pd.DataFrame({
        "phone_id": [1, 2, 3, 4, 5],
        "cost_inr": [8000.0, 15000.0, 50000.0, 9000.0, 18000.0],
        "price_tier": ["budget", "mid", "flagship", "budget", "mid"],
    })


class TestEnforceBudget:

    def test_allocated_cost_never_exceeds_budget(self):
        """Core invariant: total spend <= budget."""
        recs = _make_recs(50)
        phones = _make_phones()
        budget = 500_000.0

        result = enforce_budget(recs, phones, budget)
        allocated = result[result["budget_allocated"] == 1]
        cost_map = phones.set_index("phone_id")["cost_inr"]
        total_spend = (allocated["reorder_units"] * allocated["phone_id"].map(cost_map)).sum()
        assert total_spend <= budget + 1e-6, (
            f"Budget exceeded: {total_spend:.2f} > {budget:.2f}"
        )

    def test_allocated_cost_never_exceeds_budget_large(self):
        """Same invariant with a large set of recommendations."""
        recs = _make_recs(500)
        phones = _make_phones()
        budget = 1_000_000.0
        result = enforce_budget(recs, phones, budget)
        allocated = result[result["budget_allocated"] == 1]
        cost_map = phones.set_index("phone_id")["cost_inr"]
        total_spend = (allocated["reorder_units"] * allocated["phone_id"].map(cost_map)).sum()
        assert total_spend <= budget + 1e-6

    def test_higher_score_prioritised(self):
        """A dropped item must have a lower score than all allocated items (when both exist)."""
        recs = _make_recs(100, seed=7)
        phones = _make_phones()
        budget = 200_000.0

        result = enforce_budget(recs, phones, budget)
        allocated_scores = result[result["budget_allocated"] == 1]["score"]
        dropped_scores = result[
            (result["budget_allocated"] == 0) & (result["reorder_units"] > 0)
        ]["score"]

        if not allocated_scores.empty and not dropped_scores.empty:
            assert allocated_scores.min() >= dropped_scores.max() - 1e-9, (
                "A lower-score item was allocated while a higher-score item was dropped."
            )

    def test_row_count_unchanged(self):
        """enforce_budget must not drop or add rows."""
        recs = _make_recs(30)
        phones = _make_phones()
        result = enforce_budget(recs, phones, 1_000_000.0)
        assert len(result) == len(recs)

    def test_budget_allocated_values_are_0_or_1(self):
        recs = _make_recs(20)
        phones = _make_phones()
        result = enforce_budget(recs, phones, 300_000.0)
        assert set(result["budget_allocated"].unique()).issubset({0, 1})

    def test_tiny_budget_allocates_nothing_or_one(self):
        """A very tiny budget should result in 0 or 1 allocations only."""
        recs = _make_recs(10)
        phones = _make_phones()
        result = enforce_budget(recs, phones, budget_inr=1.0)
        assert result["budget_allocated"].sum() <= 1


class TestComputeBudgetUtilization:

    def test_returns_budget_summary(self, sample_phones):
        recs = _make_recs(20)
        phones = _make_phones()
        result = enforce_budget(recs, phones, 500_000.0)
        summary = compute_budget_utilization(result, phones, 500_000.0)
        assert isinstance(summary, BudgetSummary)

    def test_utilization_between_0_and_100(self, sample_phones):
        recs = _make_recs(30)
        phones = _make_phones()
        result = enforce_budget(recs, phones, 500_000.0)
        summary = compute_budget_utilization(result, phones, 500_000.0)
        assert 0.0 <= summary.utilization_pct <= 100.0

    def test_allocated_plus_remaining_equals_total(self):
        recs = _make_recs(30)
        phones = _make_phones()
        budget = 500_000.0
        result = enforce_budget(recs, phones, budget)
        summary = compute_budget_utilization(result, phones, budget)
        assert abs(summary.allocated_inr + summary.remaining_inr - budget) < 1.0
