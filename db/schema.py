"""
db/schema.py
------------
Defines and initializes all SQLite tables for MobiMart.
Call init_db() once to create the database.
Call get_connection() everywhere else to query or write data.
"""

import sqlite3
import os
import warnings


# ── helpers ──────────────────────────────────────────────────────────────────

def get_connection(db_path: str = "db/mobimart.db") -> sqlite3.Connection:
    """
    Returns a SQLite connection with row_factory set so rows behave like dicts.
    Auto-creates tables if the database file does not exist yet.
    """
    db_exists = os.path.exists(db_path)
    if not db_exists:
        warnings.warn(
            f"Database not found at '{db_path}'. "
            "Tables will be created but no seed data exists yet. "
            "Run `python data/seed.py` to populate the database.",
            UserWarning,
            stacklevel=2,
        )
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")   # better concurrent reads
    conn.execute("PRAGMA foreign_keys=ON;")
    if not db_exists:
        init_db(db_path, conn=conn)
    return conn


def init_db(
    db_path: str = "db/mobimart.db",
    conn: sqlite3.Connection | None = None,
) -> sqlite3.Connection:
    """
    Creates all tables if they do not exist.
    Safe to call multiple times (uses CREATE TABLE IF NOT EXISTS).
    Returns the connection.
    """
    if conn is None:
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        conn = sqlite3.connect(db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")

    ddl_statements = _build_ddl()
    with conn:
        for stmt in ddl_statements:
            conn.execute(stmt)
    return conn


# ── DDL ──────────────────────────────────────────────────────────────────────

def _build_ddl() -> list[str]:
    """Returns all CREATE TABLE and CREATE INDEX statements."""
    return [
        # ── stores ────────────────────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS stores (
            store_id         INTEGER PRIMARY KEY,
            store_name       TEXT    NOT NULL,
            city             TEXT    NOT NULL,
            tier             TEXT    NOT NULL CHECK(tier IN ('metro','tier1','tier2')),
            size_sqft        INTEGER,
            monthly_footfall INTEGER,
            region           TEXT    NOT NULL CHECK(region IN ('north','south','east','west','central')),
            latitude         REAL,
            longitude        REAL
        )
        """,

        # ── phones ────────────────────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS phones (
            phone_id           INTEGER PRIMARY KEY,
            brand              TEXT    NOT NULL,
            model_name         TEXT    NOT NULL,
            sku                TEXT    UNIQUE NOT NULL,
            price_tier         TEXT    NOT NULL CHECK(price_tier IN ('budget','mid','premium','flagship')),
            mrp_inr            REAL    NOT NULL CHECK(mrp_inr > 0),
            cost_inr           REAL    NOT NULL CHECK(cost_inr > 0 AND cost_inr < mrp_inr),
            gross_margin_pct   REAL    NOT NULL,
            launch_date        TEXT    NOT NULL,
            is_eol             INTEGER NOT NULL DEFAULT 0 CHECK(is_eol IN (0,1)),
            successor_phone_id INTEGER REFERENCES phones(phone_id)
        )
        """,

        # ── inventory ─────────────────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS inventory (
            inventory_id     INTEGER PRIMARY KEY,
            store_id         INTEGER NOT NULL REFERENCES stores(store_id),
            phone_id         INTEGER NOT NULL REFERENCES phones(phone_id),
            units_on_hand    INTEGER NOT NULL DEFAULT 0 CHECK(units_on_hand >= 0),
            units_in_transit INTEGER NOT NULL DEFAULT 0 CHECK(units_in_transit >= 0),
            last_updated     TEXT    NOT NULL,
            UNIQUE(store_id, phone_id)
        )
        """,

        # ── sales_history ─────────────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS sales_history (
            sale_id         INTEGER PRIMARY KEY,
            store_id        INTEGER NOT NULL REFERENCES stores(store_id),
            phone_id        INTEGER NOT NULL REFERENCES phones(phone_id),
            week_start_date TEXT    NOT NULL,
            units_sold      INTEGER NOT NULL DEFAULT 0 CHECK(units_sold >= 0),
            revenue_inr     REAL    NOT NULL DEFAULT 0.0 CHECK(revenue_inr >= 0)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_sales_store_phone ON sales_history(store_id, phone_id)",
        "CREATE INDEX IF NOT EXISTS idx_sales_date ON sales_history(week_start_date)",

        # ── plan_runs ─────────────────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS plan_runs (
            run_id                        INTEGER PRIMARY KEY,
            run_date                      TEXT    NOT NULL,
            week_start_date               TEXT    NOT NULL,
            total_budget_inr              REAL    NOT NULL,
            allocated_budget_inr          REAL    NOT NULL,
            engine_projected_margin_inr   REAL,
            baseline_projected_margin_inr REAL,
            margin_improvement_pct        REAL,
            units_recommended             INTEGER,
            run_mode                      TEXT    DEFAULT 'auto' CHECK(run_mode IN ('auto','simulation')),
            scenario_params               TEXT
        )
        """,

        # ── weekly_recommendations ────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS weekly_recommendations (
            rec_id                INTEGER PRIMARY KEY,
            run_id                INTEGER NOT NULL REFERENCES plan_runs(run_id),
            store_id              INTEGER NOT NULL REFERENCES stores(store_id),
            phone_id              INTEGER NOT NULL REFERENCES phones(phone_id),
            recommended_units     INTEGER NOT NULL,
            reorder_units         INTEGER NOT NULL,
            projected_revenue_inr REAL,
            projected_margin_inr  REAL,
            score                 REAL,
            action_type           TEXT    NOT NULL
                CHECK(action_type IN ('order','hold','transfer_in','transfer_out','markdown')),
            transfer_to_store_id  INTEGER REFERENCES stores(store_id),
            rationale             TEXT,
            budget_allocated      INTEGER NOT NULL DEFAULT 1 CHECK(budget_allocated IN (0,1))
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_rec_run   ON weekly_recommendations(run_id)",
        "CREATE INDEX IF NOT EXISTS idx_rec_store ON weekly_recommendations(store_id)",

        # ── eol_classifications ───────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS eol_classifications (
            eol_id                   INTEGER PRIMARY KEY,
            run_id                   INTEGER NOT NULL REFERENCES plan_runs(run_id),
            phone_id                 INTEGER NOT NULL REFERENCES phones(phone_id),
            eol_action               TEXT    NOT NULL
                CHECK(eol_action IN ('hold','transfer','markdown')),
            weeks_since_peak         INTEGER,
            sales_decline_pct        REAL,
            capital_at_risk_inr      REAL,
            recommended_markdown_pct REAL    DEFAULT 0.0
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_eol_run ON eol_classifications(run_id)",

        # ── baseline_comparison ───────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS baseline_comparison (
            comparison_id                  INTEGER PRIMARY KEY,
            run_id                         INTEGER NOT NULL REFERENCES plan_runs(run_id),
            engine_total_cost_inr          REAL,
            baseline_total_cost_inr        REAL,
            engine_projected_revenue_inr   REAL,
            baseline_projected_revenue_inr REAL,
            engine_projected_margin_inr    REAL,
            baseline_projected_margin_inr  REAL,
            margin_improvement_pct         REAL,
            units_reallocated              INTEGER,
            stores_improved                INTEGER
        )
        """,

        # ── scorecard ─────────────────────────────────────────────────────────
        """
        CREATE TABLE IF NOT EXISTS scorecard (
            scorecard_id            INTEGER PRIMARY KEY,
            run_id                  INTEGER NOT NULL REFERENCES plan_runs(run_id),
            metric                  TEXT NOT NULL,
            engine_value            REAL,
            baseline_value          REAL,
            unit                    TEXT,
            engine_wins             INTEGER DEFAULT 1
        )
        """,
    ]


# ── quick test ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    conn = init_db()
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [row[0] for row in cursor.fetchall()]
    print("Tables created:", tables)
    conn.close()
