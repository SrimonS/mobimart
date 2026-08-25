"""
data/seed.py
------------
Generates all master data and 12 months of realistic synthetic sales history,
then writes everything to the SQLite database.

Run once:
    python data/seed.py

Reset and re-seed:
    python data/seed.py --reset
"""

import sys
import os
import argparse
import sqlite3
import math
import random
from datetime import date, timedelta

import numpy as np
import pandas as pd

# make sure project root is on the path so db.schema is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db.schema import init_db, get_connection

# ── constants ─────────────────────────────────────────────────────────────────

DB_PATH = "db/mobimart.db"
SEED = 42
N_STORES = 25
N_PHONES = 60
N_EOL = 9          # phones that will be marked end-of-life
WEEKS = 52         # 12 months of history
START_DATE = "2025-01-06"   # first Monday of 2025


# ── Karnataka store data ──────────────────────────────────────────────────────

# (city, tier, region, approx_lat, approx_lon, footfall_base)
_CITY_POOL = [
    # Bengaluru – 12 stores
    ("Bengaluru", "metro", "south", 12.9716, 77.5946, 9000),
    ("Bengaluru", "metro", "south", 12.9352, 77.6245, 8500),
    ("Bengaluru", "metro", "south", 13.0358, 77.5970, 8000),
    ("Bengaluru", "metro", "south", 12.9767, 77.5713, 7800),
    ("Bengaluru", "metro", "south", 12.9141, 77.6380, 8200),
    ("Bengaluru", "metro", "south", 13.0120, 77.5569, 7600),
    ("Bengaluru", "metro", "south", 12.9630, 77.7090, 8100),
    ("Bengaluru", "metro", "south", 12.8845, 77.6155, 7900),
    ("Bengaluru", "metro", "south", 13.0671, 77.5952, 7500),
    ("Bengaluru", "metro", "south", 12.9980, 77.6980, 7700),
    ("Bengaluru", "metro", "south", 12.9200, 77.5100, 8300),
    ("Bengaluru", "metro", "south", 12.9500, 77.6800, 8600),
    # Mysuru – 4 stores
    ("Mysuru", "tier1", "south", 12.2958, 76.6394, 4000),
    ("Mysuru", "tier1", "south", 12.3090, 76.6551, 3800),
    ("Mysuru", "tier1", "south", 12.2736, 76.6587, 3600),
    ("Mysuru", "tier1", "south", 12.2840, 76.6440, 3500),
    # Hubballi – 3 stores
    ("Hubballi", "tier1", "north", 15.3647, 75.1240, 3200),
    ("Hubballi", "tier1", "north", 15.3456, 75.1356, 3000),
    ("Hubballi", "tier1", "north", 15.3750, 75.1190, 2900),
    # Other tier-2 cities – 6 stores
    ("Mangaluru", "tier2", "west",    12.9141, 74.8560, 2500),
    ("Belagavi",  "tier2", "north",   15.8497, 74.4977, 2200),
    ("Davangere", "tier2", "central", 14.4644, 75.9218, 2000),
    ("Shivamogga", "tier2", "central", 13.9299, 75.5681, 1900),
    ("Tumakuru",  "tier2", "south",   13.3379, 77.1173, 1800),
    ("Vijayapura", "tier2", "north",  16.8302, 75.7100, 1700),
]


# ── phone catalog data ────────────────────────────────────────────────────────

_BRANDS = ["Samsung", "Apple", "OnePlus", "Xiaomi", "Realme",
           "Vivo", "OPPO", "iQOO", "Nothing", "Motorola"]

# (brand, model_suffix, price_tier, mrp_low, mrp_high, margin_pct_low, margin_pct_high)
_PHONE_TEMPLATES = [
    # Budget phones  ₹8k–15k
    ("Xiaomi",   "Redmi 13C",       "budget", 8_499,  10_999, 0.12, 0.18),
    ("Realme",   "C67",             "budget", 9_499,  11_999, 0.12, 0.18),
    ("Samsung",  "Galaxy A05",      "budget", 8_999,  10_499, 0.11, 0.17),
    ("Motorola", "G34 5G",          "budget", 10_499, 12_999, 0.13, 0.19),
    ("Vivo",     "Y18",             "budget", 9_999,  11_499, 0.12, 0.17),
    ("OPPO",     "A38",             "budget", 10_999, 13_499, 0.13, 0.18),
    ("Xiaomi",   "Redmi A3",        "budget", 7_999,   9_499, 0.11, 0.16),
    ("Realme",   "Narzo N53",       "budget", 8_499,  10_499, 0.12, 0.17),
    ("Samsung",  "Galaxy A15",      "budget", 11_999, 14_999, 0.14, 0.19),
    ("Motorola", "E13",             "budget", 7_499,   9_999, 0.11, 0.16),
    # Mid phones  ₹15k–30k
    ("Samsung",  "Galaxy A35",      "mid", 19_999, 24_999, 0.16, 0.22),
    ("OnePlus",  "Nord CE4 Lite",   "mid", 17_999, 21_999, 0.15, 0.21),
    ("Xiaomi",   "Redmi Note 13",   "mid", 16_999, 20_999, 0.15, 0.21),
    ("Realme",   "12 Pro",          "mid", 22_999, 27_999, 0.17, 0.23),
    ("Vivo",     "V30 Lite",        "mid", 21_999, 26_999, 0.16, 0.22),
    ("iQOO",     "Z9 5G",           "mid", 18_999, 22_999, 0.16, 0.21),
    ("Nothing",  "Phone (2a)",      "mid", 23_999, 27_999, 0.17, 0.22),
    ("OPPO",     "Reno11 F",        "mid", 20_999, 25_999, 0.16, 0.21),
    ("Samsung",  "Galaxy M35",      "mid", 18_999, 22_999, 0.15, 0.21),
    ("OnePlus",  "Nord N30 SE",     "mid", 15_999, 19_999, 0.15, 0.20),
    ("Xiaomi",   "Poco M6 Pro",     "mid", 17_499, 21_499, 0.15, 0.21),
    ("Motorola", "G85",             "mid", 18_999, 22_999, 0.16, 0.21),
    ("Vivo",     "T3x 5G",          "mid", 16_999, 20_499, 0.15, 0.21),
    ("Realme",   "GT 6T",           "mid", 25_999, 29_999, 0.17, 0.23),
    ("iQOO",     "Z9s Pro",         "mid", 24_999, 28_999, 0.17, 0.22),
    # Premium phones  ₹30k–60k
    ("Samsung",  "Galaxy S23 FE",   "premium", 34_999, 44_999, 0.20, 0.28),
    ("OnePlus",  "12R",             "premium", 39_999, 49_999, 0.21, 0.28),
    ("Google",   "Pixel 8a",        "premium", 52_999, 59_999, 0.22, 0.29),
    ("Apple",    "iPhone 15",       "premium", 54_999, 59_999, 0.23, 0.30),
    ("Samsung",  "Galaxy A55",      "premium", 34_999, 39_999, 0.20, 0.27),
    ("Xiaomi",   "14 Civi",         "premium", 38_999, 44_999, 0.21, 0.28),
    ("OnePlus",  "Nord 4",          "premium", 34_999, 39_999, 0.20, 0.27),
    ("Vivo",     "V40",             "premium", 39_999, 44_999, 0.21, 0.27),
    ("OPPO",     "Reno12 Pro",      "premium", 36_999, 42_999, 0.20, 0.27),
    ("Nothing",  "Phone (2)",       "premium", 44_999, 49_999, 0.22, 0.28),
    ("iQOO",     "12",              "premium", 52_999, 59_999, 0.22, 0.29),
    ("Motorola", "Edge 50 Pro",     "premium", 31_999, 37_999, 0.20, 0.26),
    ("Samsung",  "Galaxy S23",      "premium", 54_999, 59_999, 0.23, 0.29),
    ("Xiaomi",   "Poco F6 Pro",     "premium", 44_999, 52_999, 0.22, 0.28),
    ("OnePlus",  "12",              "premium", 56_999, 59_999, 0.23, 0.29),
    # Flagship phones  ₹60k+
    ("Apple",    "iPhone 15 Pro",   "flagship", 129_900, 139_900, 0.25, 0.32),
    ("Apple",    "iPhone 15 Pro Max","flagship", 159_900, 179_900, 0.25, 0.32),
    ("Samsung",  "Galaxy S24",      "flagship",  74_999,  84_999, 0.24, 0.31),
    ("Samsung",  "Galaxy S24+",     "flagship",  99_999, 109_999, 0.25, 0.31),
    ("Samsung",  "Galaxy S24 Ultra","flagship", 129_999, 139_999, 0.26, 0.32),
    ("OnePlus",  "12 Pro",          "flagship",  69_999,  79_999, 0.24, 0.30),
    ("Google",   "Pixel 8 Pro",     "flagship",  84_999,  94_999, 0.24, 0.31),
    ("Xiaomi",   "14 Pro",          "flagship",  69_999,  79_999, 0.24, 0.30),
    ("Apple",    "iPhone 16",       "flagship",  79_900,  89_900, 0.25, 0.31),
    ("Apple",    "iPhone 16 Pro",   "flagship", 119_900, 134_900, 0.26, 0.32),
    ("Samsung",  "Galaxy Z Flip 5", "flagship",  99_999, 109_999, 0.25, 0.31),
    ("Samsung",  "Galaxy Z Fold 5", "flagship", 154_999, 164_999, 0.26, 0.32),
    ("Apple",    "iPhone 16 Pro Max","flagship", 144_900, 159_900, 0.27, 0.33),
    ("OnePlus",  "Open",            "flagship", 129_999, 139_999, 0.25, 0.31),
    ("Google",   "Pixel 9",         "flagship",  79_900,  89_900, 0.24, 0.30),
]

# Indices (0-based) from _PHONE_TEMPLATES that should be EOL
_EOL_INDICES = [0, 2, 6, 9, 10, 16, 25, 36, 40]   # 9 phones


# ── festival / spike calendar ─────────────────────────────────────────────────

def _festival_multiplier(week_date: date) -> float:
    """Returns a sales multiplier for known Indian festival weeks."""
    m, d = week_date.month, week_date.day
    # Diwali 2025: ~Oct 20
    if m == 10 and 19 <= d <= 25:
        return 2.8
    # Ugadi 2025: ~Mar 30
    if m == 3 and 28 <= d <= 31:
        return 2.0
    # Dasara 2025: ~Oct 2
    if m == 10 and 1 <= d <= 7:
        return 1.8
    # Independence Day
    if m == 8 and 11 <= d <= 17:
        return 1.5
    # New Year
    if m == 1 and 1 <= d <= 7:
        return 1.6
    # Christmas / year-end
    if m == 12 and 22 <= d <= 31:
        return 1.5
    return 1.0


# ── generators ────────────────────────────────────────────────────────────────

def generate_stores(n: int = N_STORES, seed: int = SEED) -> pd.DataFrame:
    """
    Returns a DataFrame of 25 Karnataka mobile stores.
    Columns: store_id, store_name, city, tier, size_sqft,
             monthly_footfall, region, latitude, longitude
    """
    rng = random.Random(seed)
    rows = []
    for i, (city, tier, region, lat, lon, footfall_base) in enumerate(_CITY_POOL[:n], start=1):
        # add small jitter so duplicate-city stores have slightly different coords
        lat_j = lat + rng.uniform(-0.02, 0.02)
        lon_j = lon + rng.uniform(-0.02, 0.02)
        footfall = int(footfall_base * rng.uniform(0.85, 1.15))
        size = rng.choice([800, 1000, 1200, 1500, 2000])
        rows.append({
            "store_id": i,
            "store_name": f"MobiMart {city} {i:02d}",
            "city": city,
            "tier": tier,
            "size_sqft": size,
            "monthly_footfall": footfall,
            "region": region,
            "latitude": round(lat_j, 6),
            "longitude": round(lon_j, 6),
        })
    return pd.DataFrame(rows)


def generate_phones(n: int = N_PHONES, seed: int = SEED) -> pd.DataFrame:
    """
    Returns a DataFrame of 60 phone models.
    Columns: phone_id, brand, model_name, sku, price_tier,
             mrp_inr, cost_inr, gross_margin_pct, launch_date, is_eol,
             successor_phone_id
    """
    rng = random.Random(seed)
    rows = []
    templates = _PHONE_TEMPLATES[:n]

    for i, (brand, model, tier, mrp_lo, mrp_hi, mgn_lo, mgn_hi) in enumerate(templates, start=1):
        mrp = rng.randint(mrp_lo, mrp_hi)
        mgn = rng.uniform(mgn_lo, mgn_hi)
        cost = round(mrp * (1 - mgn), 2)
        gross_margin_pct = round((mrp - cost) / mrp, 4)
        launch_year = rng.choice([2023, 2024, 2025])
        launch_month = rng.randint(1, 12)
        launch_day = rng.randint(1, 28)
        is_eol = 1 if (i - 1) in _EOL_INDICES else 0
        rows.append({
            "phone_id": i,
            "brand": brand,
            "model_name": model,
            "sku": f"SKU-{brand[:3].upper()}-{i:04d}",
            "price_tier": tier,
            "mrp_inr": float(mrp),
            "cost_inr": float(cost),
            "gross_margin_pct": gross_margin_pct,
            "launch_date": f"{launch_year}-{launch_month:02d}-{launch_day:02d}",
            "is_eol": is_eol,
            "successor_phone_id": None,
        })

    df = pd.DataFrame(rows)

    # For EOL phones, assign a successor where sensible
    # (budget EOL → next budget phone, etc.)
    eol_ids = df[df["is_eol"] == 1]["phone_id"].tolist()
    non_eol = df[df["is_eol"] == 0]
    for eid in eol_ids:
        eol_tier = df.loc[df["phone_id"] == eid, "price_tier"].values[0]
        candidates = non_eol[non_eol["price_tier"] == eol_tier]["phone_id"].tolist()
        if candidates:
            successor = rng.choice(candidates)
            df.loc[df["phone_id"] == eid, "successor_phone_id"] = int(successor)

    return df


def generate_sales_history(
    stores: pd.DataFrame,
    phones: pd.DataFrame,
    start_date: str = START_DATE,
    weeks: int = WEEKS,
    seed: int = SEED,
) -> pd.DataFrame:
    """
    Generates weekly sales records for all 25 stores × phones × 52 weeks.

    Realism features:
    - Metro stores (Bengaluru) sell more flagship/premium; tier-2 sell more budget
    - Each store has a unique phone popularity mix
    - Festival spikes (Diwali, Ugadi, Dasara, New Year)
    - EOL phones decline monotonically over last 24 weeks
    - New phones (launched within the history window) cannibalise their predecessors:
      when a successor phone is in the catalog, its predecessor's sales decay
      proportionally as the successor ramps up
    """
    rng = np.random.default_rng(seed)

    start = date.fromisoformat(start_date)
    week_dates = [start + timedelta(weeks=w) for w in range(weeks)]

    # Base demand by tier (units/week for a "medium" store)
    base_demand = {
        "budget":   5.0,
        "mid":      3.0,
        "premium":  1.5,
        "flagship": 0.6,
    }

    # City-tier demand multiplier — metro stores skew premium/flagship,
    # tier-2 stores skew budget
    city_tier_mult = {
        # (store_tier, phone_price_tier) → multiplier
        ("metro",  "budget"):   0.6,
        ("metro",  "mid"):      1.0,
        ("metro",  "premium"):  1.6,
        ("metro",  "flagship"): 2.0,
        ("tier1",  "budget"):   1.0,
        ("tier1",  "mid"):      1.2,
        ("tier1",  "premium"):  0.9,
        ("tier1",  "flagship"): 0.5,
        ("tier2",  "budget"):   1.6,
        ("tier2",  "mid"):      1.0,
        ("tier2",  "premium"):  0.5,
        ("tier2",  "flagship"): 0.2,
    }

    # Store-size multiplier based on monthly footfall
    max_footfall = stores["monthly_footfall"].max()
    store_mult = (stores["monthly_footfall"] / max_footfall).values  # 0.19 – 1.0

    # Build successor map: predecessor_phone_id → successor_phone_id
    # When a successor exists, predecessor sales decay as successor ramps up
    successor_map = {}   # pred_id → succ_id
    phones_indexed = phones.set_index("phone_id")
    for _, p in phones.iterrows():
        if p["successor_phone_id"] is not None:
            try:
                succ_id = int(p["successor_phone_id"])
                pred_id = int(p["phone_id"])
                successor_map[pred_id] = succ_id
            except (ValueError, TypeError):
                pass

    # Assign each successor a "launch week index" within our history window
    # so it starts with low sales and ramps up (simulating a new launch)
    successor_launch_week = {}
    for pred_id, succ_id in successor_map.items():
        # Successor "launches" somewhere in weeks 26–40 of our history
        launch_wi = int(rng.integers(26, 41))
        successor_launch_week[succ_id] = launch_wi

    eol_phone_ids = set(phones[phones["is_eol"] == 1]["phone_id"].tolist())

    records = []

    for pi, phone_row in phones.iterrows():
        pid = phone_row["phone_id"]
        tier = phone_row["price_tier"]
        mrp = phone_row["mrp_inr"]
        is_eol = phone_row["is_eol"] == 1
        base = base_demand[tier]

        # Is this phone a successor that was "launched" mid-history?
        is_new_launch = pid in successor_launch_week
        launch_wi = successor_launch_week.get(pid, 0)

        # Is this phone a predecessor with a successor?
        has_successor = pid in successor_map

        for si, store_row in stores.iterrows():
            sid = store_row["store_id"]
            smult = store_mult[si]
            store_tier = store_row["tier"]

            # City-tier multiplier
            ct_mult = city_tier_mult.get((store_tier, tier), 1.0)

            # Per-store random phone popularity factor (0.5 – 2.0)
            popularity = rng.uniform(0.5, 2.0)

            for wi, wdate in enumerate(week_dates):
                # festival multiplier
                fest_mult = _festival_multiplier(wdate)

                # EOL decline over last 24 weeks
                if is_eol and wi >= weeks - 24:
                    eol_progress = (wi - (weeks - 24)) / 24
                    eol_decline = max(0.2, 1.0 - eol_progress * 0.8)
                else:
                    eol_decline = 1.0

                # Successor cannibalisation: predecessor decays as successor ramps up
                if has_successor and wi >= launch_wi:
                    ramp_progress = min((wi - launch_wi) / 16.0, 1.0)
                    cannibalise = max(0.15, 1.0 - ramp_progress * 0.75)
                else:
                    cannibalise = 1.0

                # New launch ramp-up: successor starts at 10% demand and ramps to full
                if is_new_launch:
                    if wi < launch_wi:
                        launch_ramp = 0.0   # not launched yet
                    else:
                        ramp_progress = min((wi - launch_wi) / 12.0, 1.0)
                        launch_ramp = 0.10 + ramp_progress * 0.90
                else:
                    launch_ramp = 1.0

                # weekly random variation ±25%
                noise = rng.uniform(0.75, 1.25)

                mu = (base * smult * ct_mult * popularity
                      * fest_mult * eol_decline * cannibalise * launch_ramp * noise)
                units = int(rng.poisson(max(mu, 0.01)))

                revenue = round(units * mrp, 2)
                records.append({
                    "store_id": sid,
                    "phone_id": pid,
                    "week_start_date": wdate.isoformat(),
                    "units_sold": units,
                    "revenue_inr": revenue,
                })

    return pd.DataFrame(records)


def generate_initial_inventory(
    stores: pd.DataFrame,
    phones: pd.DataFrame,
    sales_history: pd.DataFrame,
    seed: int = SEED,
) -> pd.DataFrame:
    """
    Generates current on-hand inventory for each (store, phone) pair.
    Based on recent demand (last 4 weeks) × a coverage factor (1–3 weeks).
    EOL phones have lower coverage (0.5–1.0 weeks).
    """
    rng = np.random.default_rng(seed + 1)

    # use last 4 weeks of sales as demand proxy
    all_dates = sorted(sales_history["week_start_date"].unique())
    recent_dates = all_dates[-4:]
    recent = sales_history[sales_history["week_start_date"].isin(recent_dates)]
    avg_weekly = (
        recent.groupby(["store_id", "phone_id"])["units_sold"]
        .mean()
        .reset_index()
        .rename(columns={"units_sold": "avg_weekly"})
    )

    eol_ids = set(phones[phones["is_eol"] == 1]["phone_id"].tolist())
    rows = []
    now_str = date.today().isoformat() + "T00:00:00"

    for _, row in avg_weekly.iterrows():
        sid, pid = int(row["store_id"]), int(row["phone_id"])
        avg = row["avg_weekly"]
        if pid in eol_ids:
            cover_weeks = rng.uniform(0.5, 1.5)
        else:
            cover_weeks = rng.uniform(1.0, 3.0)
        units = max(0, int(round(avg * cover_weeks)))
        rows.append({
            "store_id": sid,
            "phone_id": pid,
            "units_on_hand": units,
            "units_in_transit": 0,
            "last_updated": now_str,
        })

    return pd.DataFrame(rows)


# ── database writer ───────────────────────────────────────────────────────────

def seed_database(db_path: str = DB_PATH, seed: int = SEED, reset: bool = False) -> None:
    """
    Orchestrates all generators and writes master data to SQLite.
    If reset=True, drops and recreates the database first.
    """
    if reset and os.path.exists(db_path):
        os.remove(db_path)
        print(f"[seed] Removed existing database: {db_path}")

    conn = init_db(db_path)

    # Check if already seeded
    cursor = conn.execute("SELECT COUNT(*) FROM stores")
    if cursor.fetchone()[0] > 0 and not reset:
        print("[seed] Database already contains data. Use --reset to re-seed.")
        conn.close()
        return

    print("[seed] Generating stores...")
    stores_df = generate_stores(seed=seed)

    print("[seed] Generating phones...")
    phones_df = generate_phones(seed=seed)

    print("[seed] Generating 52 weeks of sales history (this takes ~10 seconds)...")
    sales_df = generate_sales_history(stores_df, phones_df, seed=seed)

    print("[seed] Generating initial inventory...")
    inventory_df = generate_initial_inventory(stores_df, phones_df, sales_df, seed=seed)

    print("[seed] Writing to database...")
    with conn:
        # stores
        stores_df.to_sql("stores", conn, if_exists="append", index=False)

        # phones: disable FK checks temporarily because successor_phone_id
        # is a self-referential FK and all phones are inserted in one batch.
        conn.execute("PRAGMA foreign_keys=OFF")
        phones_df.to_sql("phones", conn, if_exists="append", index=False)
        conn.execute("PRAGMA foreign_keys=ON")

        # sales_history (large: use chunked insert)
        sales_df.to_sql("sales_history", conn, if_exists="append",
                        index=False, chunksize=5000)

        # inventory
        inventory_df.to_sql("inventory", conn, if_exists="append", index=False)

    total_sales_rows = len(sales_df)
    print(f"[seed] Done.")
    print(f"  Stores       : {len(stores_df)}")
    print(f"  Phones       : {len(phones_df)}  (EOL: {phones_df['is_eol'].sum()})")
    print(f"  Sales rows   : {total_sales_rows:,}")
    print(f"  Inventory rows: {len(inventory_df):,}")
    conn.close()


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed the MobiMart database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop and recreate the database before seeding.",
    )
    parser.add_argument(
        "--db",
        default=DB_PATH,
        help=f"Path to SQLite database (default: {DB_PATH})",
    )
    args = parser.parse_args()
    seed_database(db_path=args.db, reset=args.reset)
