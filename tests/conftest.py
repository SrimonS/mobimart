"""
tests/conftest.py
-----------------
Shared pytest fixtures used by all test modules.

Provides:
  - small_db       : minimal SQLite DB (3 stores, 5 phones, 8 weeks)
  - sample_sales   : 3×5×8 = 120-row sales DataFrame
  - sample_stores  : 3-row stores DataFrame
  - sample_phones  : 5-row phones DataFrame (1 EOL)
"""

import sys
import os

import pytest
import pandas as pd
import numpy as np

# ensure project root is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.schema import init_db


# ── minimal stores / phones / sales helpers ───────────────────────────────────

def _make_stores() -> pd.DataFrame:
    return pd.DataFrame([
        {"store_id": 1, "store_name": "MobiMart Bengaluru 01", "city": "Bengaluru",
         "tier": "metro", "size_sqft": 1200, "monthly_footfall": 9000,
         "region": "south", "latitude": 12.97, "longitude": 77.59},
        {"store_id": 2, "store_name": "MobiMart Mysuru 01", "city": "Mysuru",
         "tier": "tier1", "size_sqft": 800, "monthly_footfall": 4000,
         "region": "south", "latitude": 12.30, "longitude": 76.64},
        {"store_id": 3, "store_name": "MobiMart Mangaluru 01", "city": "Mangaluru",
         "tier": "tier2", "size_sqft": 600, "monthly_footfall": 2500,
         "region": "west", "latitude": 12.91, "longitude": 74.86},
    ])


def _make_phones() -> pd.DataFrame:
    """5 phones: 3 normal + 1 EOL + 1 flagship."""
    return pd.DataFrame([
        {"phone_id": 1, "brand": "Samsung", "model_name": "Galaxy A35",
         "sku": "SKU-SAM-0001", "price_tier": "mid",
         "mrp_inr": 22000.0, "cost_inr": 17600.0, "gross_margin_pct": 0.20,
         "launch_date": "2024-03-01", "is_eol": 0, "successor_phone_id": None},
        {"phone_id": 2, "brand": "Xiaomi", "model_name": "Redmi Note 13",
         "sku": "SKU-XIA-0002", "price_tier": "mid",
         "mrp_inr": 18000.0, "cost_inr": 14400.0, "gross_margin_pct": 0.20,
         "launch_date": "2023-11-01", "is_eol": 0, "successor_phone_id": None},
        {"phone_id": 3, "brand": "Apple", "model_name": "iPhone 15 Pro",
         "sku": "SKU-APP-0003", "price_tier": "flagship",
         "mrp_inr": 134900.0, "cost_inr": 100000.0, "gross_margin_pct": 0.259,
         "launch_date": "2023-09-01", "is_eol": 0, "successor_phone_id": None},
        {"phone_id": 4, "brand": "Realme", "model_name": "C67",
         "sku": "SKU-REA-0004", "price_tier": "budget",
         "mrp_inr": 10000.0, "cost_inr": 8300.0, "gross_margin_pct": 0.17,
         "launch_date": "2023-06-01", "is_eol": 1, "successor_phone_id": 1},
        {"phone_id": 5, "brand": "OnePlus", "model_name": "Nord CE4 Lite",
         "sku": "SKU-ONE-0005", "price_tier": "mid",
         "mrp_inr": 19000.0, "cost_inr": 15200.0, "gross_margin_pct": 0.20,
         "launch_date": "2024-05-01", "is_eol": 0, "successor_phone_id": None},
    ])


def _make_sales(stores: pd.DataFrame, phones: pd.DataFrame, weeks: int = 8) -> pd.DataFrame:
    """Deterministic sales for testing: Poisson with fixed seed."""
    rng = np.random.default_rng(0)
    from datetime import date, timedelta

    start = date(2025, 1, 6)
    records = []
    for wi in range(weeks):
        wdate = (start + timedelta(weeks=wi)).isoformat()
        for _, s in stores.iterrows():
            for _, p in phones.iterrows():
                base = 3.0 if p["price_tier"] == "mid" else (
                    5.0 if p["price_tier"] == "budget" else (
                    1.0 if p["price_tier"] == "premium" else 0.5))
                # EOL phone declines in last 3 weeks
                if p["is_eol"] == 1 and wi >= weeks - 3:
                    base *= max(0.2, 1.0 - (wi - (weeks - 3)) * 0.3)
                units = int(rng.poisson(max(base, 0.1)))
                records.append({
                    "store_id": int(s["store_id"]),
                    "phone_id": int(p["phone_id"]),
                    "week_start_date": wdate,
                    "units_sold": units,
                    "revenue_inr": float(units * p["mrp_inr"]),
                })
    return pd.DataFrame(records)


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def sample_stores() -> pd.DataFrame:
    return _make_stores()


@pytest.fixture
def sample_phones() -> pd.DataFrame:
    return _make_phones()


@pytest.fixture
def sample_sales(sample_stores, sample_phones) -> pd.DataFrame:
    return _make_sales(sample_stores, sample_phones, weeks=8)


@pytest.fixture
def sample_inventory(sample_stores, sample_phones, sample_sales) -> pd.DataFrame:
    """Generate inventory from last 2 weeks of sample sales."""
    last2 = sorted(sample_sales["week_start_date"].unique())[-2:]
    recent = sample_sales[sample_sales["week_start_date"].isin(last2)]
    avg = (
        recent.groupby(["store_id", "phone_id"])["units_sold"]
        .mean()
        .reset_index()
        .rename(columns={"units_sold": "avg"})
    )
    avg["units_on_hand"] = (avg["avg"] * 1.5).round().astype(int).clip(lower=0)
    avg["units_in_transit"] = 0
    avg["last_updated"] = "2025-02-24T00:00:00"
    return avg.drop(columns=["avg"])


@pytest.fixture
def small_db(tmp_path, sample_stores, sample_phones, sample_sales, sample_inventory):
    """
    A minimal SQLite database in a temp directory.
    Contains 3 stores, 5 phones, 8 weeks of sales, and inventory.
    """
    db_path = str(tmp_path / "test_mobimart.db")
    conn = init_db(db_path)

    with conn:
        sample_stores.to_sql("stores", conn, if_exists="append", index=False)
        sample_phones.to_sql("phones", conn, if_exists="append", index=False)
        sample_sales.to_sql("sales_history", conn, if_exists="append", index=False)
        sample_inventory.to_sql("inventory", conn, if_exists="append", index=False)

    yield db_path, conn
    conn.close()
