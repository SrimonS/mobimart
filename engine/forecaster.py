"""
engine/forecaster.py
--------------------
Produces next-week unit demand forecasts for every (store, phone) pair
using a weighted moving average with linear trend adjustment.

Key idea:
  Recent weeks count more than older weeks.
  If sales are trending up, the forecast is nudged up; if declining, nudged down.
  A confidence score (0–1) reflects how much history we have.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import linregress


# ── data class ────────────────────────────────────────────────────────────────

@dataclass
class ForecastResult:
    store_id: int
    phone_id: int
    as_of_date: str
    predicted_units: float   # best estimate for next week
    lower_bound: float       # 90 % CI lower (clamped to 0)
    upper_bound: float       # 90 % CI upper
    trend_slope: float       # units/week  (negative = declining)
    confidence: float        # 0.0–1.0 based on data recency


# ── single-pair forecast ──────────────────────────────────────────────────────

def compute_forecast(
    sales_history: pd.DataFrame,
    store_id: int,
    phone_id: int,
    as_of_date: str,
    lookback_weeks: int = 8,
) -> ForecastResult:
    """
    Forecast next-week demand for one (store, phone) pair.

    Parameters
    ----------
    sales_history : DataFrame with columns [store_id, phone_id,
                    week_start_date, units_sold]
    store_id      : target store
    phone_id      : target phone
    as_of_date    : planning date (ISO string)  — only weeks before this
                    are used
    lookback_weeks: how many past weeks to include in the WMA

    Returns
    -------
    ForecastResult with predicted_units >= 0
    """
    # Filter to this pair, ordered chronologically, up to as_of_date
    mask = (
        (sales_history["store_id"] == store_id)
        & (sales_history["phone_id"] == phone_id)
        & (sales_history["week_start_date"] < as_of_date)
    )
    pair = (
        sales_history[mask]
        .sort_values("week_start_date")
        .tail(lookback_weeks)
    )

    # Not enough data → zero-confidence fallback
    if len(pair) < 2:
        warnings.warn(
            f"Insufficient history for store={store_id} phone={phone_id}. "
            "Returning zero forecast.",
            UserWarning,
            stacklevel=2,
        )
        return ForecastResult(
            store_id=store_id,
            phone_id=phone_id,
            as_of_date=as_of_date,
            predicted_units=0.0,
            lower_bound=0.0,
            upper_bound=0.0,
            trend_slope=0.0,
            confidence=0.0,
        )

    units = pair["units_sold"].values.astype(float)
    n = len(units)

    # Weighted moving average: weight[i] = i+1 (most recent week = n)
    weights = np.arange(1, n + 1, dtype=float)
    wma = float(np.dot(units, weights) / weights.sum())

    # Linear trend via least-squares regression
    x = np.arange(n, dtype=float)
    if n >= 3:
        slope, _, _, _, _ = linregress(x, units)
    else:
        slope = 0.0

    # Project one week forward: WMA + trend correction
    predicted = max(0.0, wma + float(slope))

    # 90 % confidence interval using std dev of residuals
    std_dev = float(np.std(units)) if n > 1 else 0.0
    z90 = 1.645
    lower = max(0.0, predicted - z90 * std_dev)
    upper = predicted + z90 * std_dev

    # Confidence based on how much history we actually have
    confidence = min(n / lookback_weeks, 1.0)

    return ForecastResult(
        store_id=store_id,
        phone_id=phone_id,
        as_of_date=as_of_date,
        predicted_units=round(predicted, 4),
        lower_bound=round(lower, 4),
        upper_bound=round(upper, 4),
        trend_slope=round(float(slope), 4),
        confidence=round(confidence, 4),
    )


# ── bulk forecast (all pairs) ─────────────────────────────────────────────────

def compute_all_forecasts(
    sales_history: pd.DataFrame,
    as_of_date: str,
    lookback_weeks: int = 8,
) -> pd.DataFrame:
    """
    Compute forecasts for every (store_id, phone_id) pair present in
    sales_history.

    Uses groupby + apply for efficiency instead of a Python loop.

    Returns
    -------
    DataFrame with columns:
        store_id, phone_id, as_of_date, predicted_units, lower_bound,
        upper_bound, trend_slope, confidence
    """
    # Restrict to data before as_of_date
    hist = sales_history[sales_history["week_start_date"] < as_of_date].copy()

    def _forecast_group(grp: pd.DataFrame) -> pd.Series:
        grp_sorted = grp.sort_values("week_start_date").tail(lookback_weeks)
        units = grp_sorted["units_sold"].values.astype(float)
        n = len(units)

        if n < 2:
            return pd.Series({
                "predicted_units": 0.0,
                "lower_bound": 0.0,
                "upper_bound": 0.0,
                "trend_slope": 0.0,
                "confidence": 0.0,
            })

        weights = np.arange(1, n + 1, dtype=float)
        wma = float(np.dot(units, weights) / weights.sum())

        x = np.arange(n, dtype=float)
        slope = float(linregress(x, units).slope) if n >= 3 else 0.0

        predicted = max(0.0, wma + slope)
        std_dev = float(np.std(units))
        z90 = 1.645
        lower = max(0.0, predicted - z90 * std_dev)
        upper = predicted + z90 * std_dev
        confidence = min(n / lookback_weeks, 1.0)

        return pd.Series({
            "predicted_units": round(predicted, 4),
            "lower_bound": round(lower, 4),
            "upper_bound": round(upper, 4),
            "trend_slope": round(slope, 4),
            "confidence": round(confidence, 4),
        })

    results = (
        hist.groupby(["store_id", "phone_id"])
        .apply(_forecast_group, include_groups=False)
        .reset_index()
    )
    results["as_of_date"] = as_of_date
    return results
