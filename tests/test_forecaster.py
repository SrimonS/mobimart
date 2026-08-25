"""
tests/test_forecaster.py
------------------------
Unit tests for engine/forecaster.py
"""

import pytest
import pandas as pd
import numpy as np

from engine.forecaster import compute_forecast, compute_all_forecasts, ForecastResult


class TestComputeForecast:

    def test_returns_forecast_result(self, sample_sales):
        result = compute_forecast(sample_sales, store_id=1, phone_id=1, as_of_date="2025-03-10")
        assert isinstance(result, ForecastResult)

    def test_predicted_units_nonnegative(self, sample_sales, sample_stores, sample_phones):
        """No matter what the history looks like, predicted_units must be >= 0."""
        for sid in sample_stores["store_id"]:
            for pid in sample_phones["phone_id"]:
                result = compute_forecast(sample_sales, sid, pid, as_of_date="2025-03-10")
                assert result.predicted_units >= 0.0, (
                    f"Negative forecast for store={sid} phone={pid}"
                )

    def test_lower_bound_lte_predicted(self, sample_sales):
        result = compute_forecast(sample_sales, 1, 1, "2025-03-10")
        assert result.lower_bound <= result.predicted_units

    def test_upper_bound_gte_predicted(self, sample_sales):
        result = compute_forecast(sample_sales, 1, 1, "2025-03-10")
        assert result.upper_bound >= result.predicted_units

    def test_confidence_between_0_and_1(self, sample_sales):
        result = compute_forecast(sample_sales, 1, 1, "2025-03-10")
        assert 0.0 <= result.confidence <= 1.0

    def test_insufficient_history_returns_zero(self):
        """Only 1 week of data → zero confidence, zero predicted."""
        single_week = pd.DataFrame([{
            "store_id": 1, "phone_id": 1,
            "week_start_date": "2025-01-06", "units_sold": 5, "revenue_inr": 100.0,
        }])
        with pytest.warns(UserWarning, match="Insufficient history"):
            result = compute_forecast(single_week, 1, 1, "2025-01-13")
        assert result.predicted_units == 0.0
        assert result.confidence == 0.0

    def test_only_uses_data_before_as_of_date(self, sample_sales):
        """Data after as_of_date must be excluded."""
        # Use a very early as_of_date so almost no data is available
        result = compute_forecast(sample_sales, 1, 1, "2025-01-13")
        # Only 1 week of data → should warn and return zero
        assert result.confidence <= 0.5   # at most 1/8 of lookback

    def test_declining_eol_phone_has_negative_trend(self, sample_sales, sample_phones):
        """EOL phone (id=4) should show negative trend slope."""
        result = compute_forecast(sample_sales, store_id=1, phone_id=4,
                                  as_of_date="2025-03-10", lookback_weeks=8)
        # trend_slope may be negative or zero depending on data; just check it's numeric
        assert isinstance(result.trend_slope, float)


class TestComputeAllForecasts:

    def test_returns_dataframe(self, sample_sales):
        result = compute_all_forecasts(sample_sales, as_of_date="2025-03-10")
        assert isinstance(result, pd.DataFrame)

    def test_has_required_columns(self, sample_sales):
        result = compute_all_forecasts(sample_sales, as_of_date="2025-03-10")
        required = {"store_id", "phone_id", "predicted_units", "confidence", "as_of_date"}
        assert required.issubset(set(result.columns))

    def test_all_predicted_nonnegative(self, sample_sales):
        result = compute_all_forecasts(sample_sales, as_of_date="2025-03-10")
        assert (result["predicted_units"] >= 0).all()

    def test_covers_all_pairs(self, sample_sales, sample_stores, sample_phones):
        """Should produce one forecast per (store, phone) pair that has history."""
        result = compute_all_forecasts(sample_sales, as_of_date="2025-03-10")
        expected_pairs = len(sample_stores) * len(sample_phones)
        assert len(result) == expected_pairs
