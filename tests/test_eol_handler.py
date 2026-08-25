"""
tests/test_eol_handler.py
--------------------------
Unit tests for engine/eol_handler.py
"""

import pytest
import pandas as pd

from engine.eol_handler import classify_eol_phones, apply_eol_rules, EOLClassification


class TestClassifyEolPhones:

    def test_returns_dataframe(self, sample_phones, sample_sales, sample_inventory):
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        assert isinstance(result, pd.DataFrame)

    def test_only_eol_phones_returned(self, sample_phones, sample_sales, sample_inventory):
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        eol_ids = set(sample_phones[sample_phones["is_eol"] == 1]["phone_id"])
        assert set(result["phone_id"]).issubset(eol_ids)

    def test_action_values_valid(self, sample_phones, sample_sales, sample_inventory):
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        valid_actions = {"hold", "transfer", "markdown"}
        for _, row in result.iterrows():
            assert row["eol_action"] in valid_actions, (
                f"Invalid action '{row['eol_action']}' for phone {row['phone_id']}"
            )

    def test_capital_at_risk_nonnegative(self, sample_phones, sample_sales, sample_inventory):
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        assert (result["capital_at_risk_inr"] >= 0).all()

    def test_markdown_pct_valid_for_markdown_action(self, sample_phones, sample_sales, sample_inventory):
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        markdown_rows = result[result["eol_action"] == "markdown"]
        for _, row in markdown_rows.iterrows():
            assert 0.10 <= row["recommended_markdown_pct"] <= 0.50, (
                f"Markdown pct {row['recommended_markdown_pct']} out of range"
            )

    def test_non_markdown_rows_have_zero_markdown_pct(self, sample_phones, sample_sales, sample_inventory):
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        non_markdown = result[result["eol_action"] != "markdown"]
        assert (non_markdown["recommended_markdown_pct"] == 0.0).all()

    def test_no_active_phones_in_result(self, sample_phones, sample_sales, sample_inventory):
        """Active (non-EOL) phones should never appear in the result."""
        active_ids = set(sample_phones[sample_phones["is_eol"] == 0]["phone_id"])
        result = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        assert len(set(result["phone_id"]).intersection(active_ids)) == 0

    def test_empty_phones_returns_empty_df(self, sample_sales, sample_inventory):
        no_eol_phones = pd.DataFrame(columns=["phone_id", "is_eol", "model_name", "cost_inr"])
        result = classify_eol_phones(no_eol_phones, sample_sales, sample_inventory, "2025-03-10")
        assert result.empty

    def test_deterministic_same_inputs(self, sample_phones, sample_sales, sample_inventory):
        """Same inputs → same outputs (no randomness)."""
        r1 = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        r2 = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        pd.testing.assert_frame_equal(r1.reset_index(drop=True), r2.reset_index(drop=True))


class TestApplyEolRules:

    def _make_recs(self, sample_stores, sample_phones) -> pd.DataFrame:
        rows = []
        for _, s in sample_stores.iterrows():
            for _, p in sample_phones.iterrows():
                rows.append({
                    "store_id": int(s["store_id"]),
                    "phone_id": int(p["phone_id"]),
                    "recommended_units": 3,
                    "reorder_units": 2,
                    "projected_revenue_inr": 1000.0,
                    "projected_margin_inr": 200.0,
                    "score": 1.5,
                    "action_type": "order",
                    "rationale": "test",
                    "budget_allocated": 0,
                })
        return pd.DataFrame(rows)

    def test_hold_sets_reorder_to_zero(self, sample_stores, sample_phones, sample_sales, sample_inventory):
        eol = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        recs = self._make_recs(sample_stores, sample_phones)
        result = apply_eol_rules(recs, eol, sample_inventory)

        for _, eol_row in eol[eol["eol_action"] == "hold"].iterrows():
            pid = eol_row["phone_id"]
            affected = result[result["phone_id"] == pid]
            # All non-transfer rows for this phone should have reorder_units == 0
            normal_rows = affected[~affected["action_type"].isin(["transfer_in", "transfer_out"])]
            assert (normal_rows["reorder_units"] == 0).all(), (
                f"Hold phone {pid} still has reorder_units > 0"
            )

    def test_markdown_sets_reorder_to_zero(self, sample_stores, sample_phones, sample_sales, sample_inventory):
        eol = classify_eol_phones(sample_phones, sample_sales, sample_inventory, "2025-03-10")
        recs = self._make_recs(sample_stores, sample_phones)
        result = apply_eol_rules(recs, eol, sample_inventory)

        for _, eol_row in eol[eol["eol_action"] == "markdown"].iterrows():
            pid = eol_row["phone_id"]
            affected = result[
                (result["phone_id"] == pid) & (result["action_type"] == "markdown")
            ]
            assert (affected["reorder_units"] == 0).all()

    def test_no_eol_classifications_unchanged(self, sample_stores, sample_phones):
        recs = self._make_recs(sample_stores, sample_phones)
        empty_eol = pd.DataFrame(columns=[
            "phone_id", "eol_action", "recommended_markdown_pct"
        ])
        result = apply_eol_rules(recs, empty_eol, pd.DataFrame())
        assert len(result) == len(recs)
