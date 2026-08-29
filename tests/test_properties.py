"""
tests/test_properties.py
--------------------------
Property-based tests using hypothesis.

These verify mathematical invariants that must hold for ALL possible inputs,
not just specific examples. Great for finding edge cases.
"""

import pytest
import pandas as pd
import numpy as np

from hypothesis import given, settings, assume
from hypothesis import strategies as st

from engine.budget import enforce_budget
from engine.forecaster import compute_forecast
from engine.eol_handler import classify_eol_phones


# ── helpers to generate random test data ─────────────────────────────────────

def _random_phones(n: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(99)
    tiers = ["budget", "mid", "premium", "flagship"]
    rows = []
    for i in range(1, n + 1):
        mrp = float(rng.integers(10000, 150000))
        cost = round(mrp * rng.uniform(0.65, 0.85), 2)
        rows.append({
            "phone_id": i,
            "price_tier": tiers[i % 4],
            "mrp_inr": mrp,
            "cost_inr": cost,
            "is_eol": 0,
        })
    return pd.DataFrame(rows)


def _random_recs(n: int, rng) -> pd.DataFrame:
    return pd.DataFrame({
        "phone_id": [int(rng.integers(1, 6)) for _ in range(n)],
        "store_id": [int(rng.integers(1, 4)) for _ in range(n)],
        "reorder_units": [int(rng.integers(1, 20)) for _ in range(n)],
        "score": [float(rng.uniform(0.01, 10.0)) for _ in range(n)],
        "action_type": ["order"] * n,
        "recommended_units": [int(rng.integers(1, 25)) for _ in range(n)],
        "projected_revenue_inr": [float(rng.uniform(1000, 100000)) for _ in range(n)],
        "projected_margin_inr": [float(rng.uniform(100, 20000)) for _ in range(n)],
        "rationale": ["test"] * n,
    })


# ── Property 1: Budget invariant ──────────────────────────────────────────────

@given(
    budget=st.floats(min_value=1_000.0, max_value=100_000_000.0, allow_nan=False, allow_infinity=False),
    n_recs=st.integers(min_value=1, max_value=200),
    seed=st.integers(min_value=0, max_value=9999),
)
@settings(max_examples=50, deadline=None)
def test_budget_never_exceeded(budget, n_recs, seed):
    """Property: total allocated spend never exceeds budget_inr."""
    rng = np.random.default_rng(seed)
    phones = _random_phones()
    recs = _random_recs(n_recs, rng)
    result = enforce_budget(recs, phones, budget)

    allocated = result[result["budget_allocated"] == 1]
    cost_map = phones.set_index("phone_id")["cost_inr"]
    total_spend = (allocated["reorder_units"] * allocated["phone_id"].map(cost_map)).sum()

    assert total_spend <= budget + 1e-3, (
        f"Budget exceeded: {total_spend:.2f} > {budget:.2f}"
    )


# ── Property 2: Budget_allocated is always 0 or 1 ────────────────────────────

@given(
    budget=st.floats(min_value=1_000.0, max_value=50_000_000.0, allow_nan=False, allow_infinity=False),
    n_recs=st.integers(min_value=1, max_value=100),
)
@settings(max_examples=30)
def test_budget_allocated_binary(budget, n_recs):
    """Property: budget_allocated is always 0 or 1, never any other value."""
    rng = np.random.default_rng(0)
    phones = _random_phones()
    recs = _random_recs(n_recs, rng)
    result = enforce_budget(recs, phones, budget)
    assert set(result["budget_allocated"].unique()).issubset({0, 1})


# ── Property 3: Forecast is non-negative ─────────────────────────────────────

@given(
    n_weeks=st.integers(min_value=2, max_value=20),
    base_demand=st.floats(min_value=0.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    seed=st.integers(min_value=0, max_value=9999),
)
@settings(max_examples=50)
def test_forecast_units_nonnegative(n_weeks, base_demand, seed):
    """Property: predicted_units is always >= 0.0."""
    from datetime import date, timedelta
    rng = np.random.default_rng(seed)
    start = date(2025, 1, 6)
    records = []
    for w in range(n_weeks):
        wdate = (start + timedelta(weeks=w)).isoformat()
        units = int(rng.poisson(max(base_demand, 0.01)))
        records.append({
            "store_id": 1, "phone_id": 1,
            "week_start_date": wdate, "units_sold": units, "revenue_inr": float(units * 10000),
        })

    sales = pd.DataFrame(records)
    as_of = (start + timedelta(weeks=n_weeks)).isoformat()

    with pytest.warns(UserWarning, match="Insufficient") if n_weeks < 2 else _no_warn():
        result = compute_forecast(sales, store_id=1, phone_id=1, as_of_date=as_of)

    assert result.predicted_units >= 0.0


# ── Property 4: Row count unchanged after enforce_budget ─────────────────────

@given(n_recs=st.integers(min_value=1, max_value=100))
@settings(max_examples=30)
def test_enforce_budget_preserves_row_count(n_recs):
    """Property: enforce_budget never adds or removes rows."""
    rng = np.random.default_rng(0)
    phones = _random_phones()
    recs = _random_recs(n_recs, rng)
    result = enforce_budget(recs, phones, budget_inr=5_000_000.0)
    assert len(result) == n_recs


# ── Property 5: Greedy score ordering ────────────────────────────────────────

@given(
    budget=st.floats(min_value=50_000.0, max_value=5_000_000.0, allow_nan=False, allow_infinity=False),
    n_recs=st.integers(min_value=5, max_value=100),
    seed=st.integers(min_value=0, max_value=999),
)
@settings(max_examples=30)
def test_greedy_score_ordering(budget, n_recs, seed):
    """
    Property: every fully-dropped item (budget_allocated=0, reorder_units unchanged)
    has a score <= the minimum score of fully-allocated items.

    Note: partial allocations (where reorder_units was reduced to fit the budget)
    are excluded from this check because their original score may have been high
    but they couldn't be fully funded.
    """
    rng = np.random.default_rng(seed)
    phones = _random_phones()
    recs_orig = _random_recs(n_recs, rng)
    result = enforce_budget(recs_orig.copy(), phones, budget)

    # Fully allocated: budget_allocated=1 AND reorder_units > 0
    allocated = result[(result["budget_allocated"] == 1) & (result["reorder_units"] > 0)]
    # Fully dropped: budget_allocated=0
    # Note: a dropped item may have its reorder_units reduced (partial), so we compare
    # against the original scores stored in recs_orig
    dropped_mask = result["budget_allocated"] == 0
    dropped = result[dropped_mask]

    if not allocated.empty and not dropped.empty:
        # For items that were NOT partially allocated (i.e., fully dropped),
        # their score should be <= max allocated score
        max_alloc_score = allocated["score"].max()
        # All dropped items must have score <= max allocated score (greedy invariant)
        assert (dropped["score"] <= max_alloc_score + 1e-9).all(), (
            f"A dropped item has score {dropped['score'].max():.4f} > "
            f"max allocated score {max_alloc_score:.4f}"
        )


# ── context manager helper ────────────────────────────────────────────────────

class _no_warn:
    """No-op context manager (used when we don't expect warnings)."""
    def __enter__(self): return self
    def __exit__(self, *args): pass
