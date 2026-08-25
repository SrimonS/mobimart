# Design Document: MobiMart Inventory Planner

## Overview

MobiMart is a weekly inventory planning system for a retail chain of 25 mobile stores across Karnataka, managing ~60 phone models under a ₹4 crore total inventory budget. The system generates realistic 12-month sales history, produces weekly stock replenishment recommendations per store, handles end-of-life (EOL) phone disposition, enforces budget constraints, compares recommendations against a last-month-sales baseline, and exposes all insights through a Streamlit owner's dashboard.

The core question the system answers is: **What phones should be sent to which stores, how many units, and why is that decision financially better than the baseline?** Every recommendation is traceable to a financial outcome (revenue potential, capital at risk, gross margin impact), making the system defensible in a live scenario — including real-time adjustments such as a new flagship replacing an existing model.

The system is built entirely in Python using Pandas for data manipulation, SQLite for persistence, Streamlit + Plotly for the dashboard, and pytest for validation.

---

## Architecture

### System Context

```mermaid
graph TD
    subgraph Data Layer
        SG[Seed Generator<br/>data/seed.py] --> DB[(SQLite<br/>mobimart.db)]
        CSV[CSV Exports<br/>data/*.csv] --> DB
    end

    subgraph Engine Layer
        DB --> FC[Forecaster<br/>engine/forecaster.py]
        DB --> BL[Baseline<br/>engine/baseline.py]
        FC --> RP[Recommender<br/>engine/recommender.py]
        BL --> RP
        RP --> EOL[EOL Handler<br/>engine/eol_handler.py]
        EOL --> BUD[Budget Enforcer<br/>engine/budget.py]
        BUD --> OUT[Recommendation Output<br/>engine/output.py]
    end

    subgraph Dashboard Layer
        OUT --> DASH[Streamlit App<br/>dashboard/app.py]
        DB --> DASH
        DASH --> OV[Overview Page]
        DASH --> SR[Store Detail Page]
        DASH --> RISK[Risk & EOL Page]
        DASH --> FIN[Financial Impact Page]
        DASH --> SIM[Live Scenario Simulator]
    end

    subgraph Test Layer
        T[pytest<br/>tests/] -.-> SG
        T -.-> FC
        T -.-> RP
        T -.-> EOL
        T -.-> BUD
    end
```

### Data Flow

```mermaid
sequenceDiagram
    participant CLI as CLI / Scheduler
    participant SG as Seed Generator
    participant DB as SQLite DB
    participant ENG as Engine Pipeline
    participant DASH as Dashboard

    CLI->>SG: generate_all(seed=42)
    SG->>DB: INSERT stores, phones, inventory, sales_history
    CLI->>ENG: run_weekly_plan(week_start_date)
    ENG->>DB: SELECT sales_history (last 12 weeks)
    ENG->>DB: SELECT current_inventory
    ENG->>ENG: forecast → recommend → eol_check → budget_enforce
    ENG->>DB: INSERT weekly_recommendations
    ENG->>DB: INSERT plan_run_log
    CLI->>DASH: streamlit run dashboard/app.py
    DASH->>DB: SELECT * for all views
    DASH-->>CLI: rendered UI
```

### Weekly Planning Pipeline

```mermaid
graph LR
    A[Load Sales History] --> B[Compute Forecasts per Store+Phone]
    B --> C[Generate Raw Recommendations]
    C --> D[Apply EOL Rules]
    D --> E[Score & Rank by Financial Value]
    E --> F[Enforce ₹4Cr Budget Cap]
    F --> G[Write Recommendations to DB]
    G --> H[Compute Baseline Comparison]
    H --> I[Store Plan Run Log]
```

---

## Components and Interfaces

### 1. Seed Generator (`data/seed.py`)

**Purpose**: Creates all master data and 12 months of realistic synthetic sales history. Runs once (or on demand with `--reset`).

**Interface**:
```python
def generate_stores(n: int = 25, seed: int = 42) -> pd.DataFrame:
    """Returns DataFrame of store master data."""

def generate_phones(n: int = 60, seed: int = 42) -> pd.DataFrame:
    """Returns DataFrame of phone catalog including EOL flags."""

def generate_sales_history(
    stores: pd.DataFrame,
    phones: pd.DataFrame,
    start_date: str = "2024-01-01",
    weeks: int = 52,
    seed: int = 42
) -> pd.DataFrame:
    """Returns weekly sales records for all store-phone combinations."""

def generate_initial_inventory(
    stores: pd.DataFrame,
    phones: pd.DataFrame,
    seed: int = 42
) -> pd.DataFrame:
    """Returns current on-hand inventory per store per phone."""

def seed_database(db_path: str = "db/mobimart.db", seed: int = 42) -> None:
    """Orchestrates all generators and writes to SQLite."""
```

**Responsibilities**:
- 25 stores with realistic Karnataka city distribution (Bengaluru: 12, Mysuru: 4, Hubballi: 3, others: 6)
- 60 phones across tiers: budget (₹8k–15k), mid (₹15k–30k), premium (₹30k–60k), flagship (₹60k+)
- 8–10 phones marked EOL with declining sales trend over last 3 months
- Sales follow weekly seasonality (weekends +20%), festival spikes (Diwali, Ugadi), and store-size scaling
- Reproducible with fixed seed

---

### 2. Database Schema (`db/schema.py`)

**Purpose**: Defines and initializes all SQLite tables.

**Interface**:
```python
def init_db(db_path: str = "db/mobimart.db") -> sqlite3.Connection:
    """Creates all tables if they don't exist. Returns connection."""

def get_connection(db_path: str = "db/mobimart.db") -> sqlite3.Connection:
    """Returns a configured SQLite connection (row_factory=Row)."""
```

**Responsibilities**:
- Define all 8 tables (see Data Models section)
- Create indexes for performance on hot query paths
- Provide migration-safe `CREATE TABLE IF NOT EXISTS` DDL

---

### 3. Forecaster (`engine/forecaster.py`)

**Purpose**: Produces next-week unit demand forecasts per (store, phone) pair using a weighted moving average with trend adjustment.

**Interface**:
```python
def compute_forecast(
    sales_history: pd.DataFrame,
    store_id: int,
    phone_id: int,
    as_of_date: str,
    lookback_weeks: int = 8
) -> ForecastResult:
    """Returns ForecastResult with predicted_units and confidence."""

def compute_all_forecasts(
    sales_history: pd.DataFrame,
    as_of_date: str,
    lookback_weeks: int = 8
) -> pd.DataFrame:
    """Vectorized forecast for all (store, phone) pairs."""

@dataclass
class ForecastResult:
    store_id: int
    phone_id: int
    as_of_date: str
    predicted_units: float
    lower_bound: float
    upper_bound: float
    trend_slope: float        # units/week (negative = declining)
    confidence: float         # 0.0–1.0 based on data recency
```

---

### 4. Baseline (`engine/baseline.py`)

**Purpose**: Implements the naive baseline: recommend the same quantity sold in the previous calendar month, distributed proportionally.

**Interface**:
```python
def compute_baseline(
    sales_history: pd.DataFrame,
    as_of_date: str,
    budget_inr: float = 40_000_000.0
) -> pd.DataFrame:
    """
    Returns baseline recommendations DataFrame with same schema
    as engine recommendations, for direct comparison.
    """

def compare_to_baseline(
    recommendations: pd.DataFrame,
    baseline: pd.DataFrame,
    phones: pd.DataFrame
) -> ComparisonResult:
    """Returns financial delta between engine and baseline."""

@dataclass
class ComparisonResult:
    engine_total_cost_inr: float
    baseline_total_cost_inr: float
    engine_projected_revenue_inr: float
    baseline_projected_revenue_inr: float
    engine_projected_margin_inr: float
    baseline_projected_margin_inr: float
    margin_improvement_pct: float
    units_reallocated: int
    stores_improved: int
```

---

### 5. Recommender (`engine/recommender.py`)

**Purpose**: Core recommendation engine. Converts forecasts into actionable stock orders per store, scored by financial value.

**Interface**:
```python
def generate_recommendations(
    forecasts: pd.DataFrame,
    inventory: pd.DataFrame,
    phones: pd.DataFrame,
    as_of_date: str
) -> pd.DataFrame:
    """
    Returns raw recommendations before EOL filtering and budget cap.
    Columns: store_id, phone_id, recommended_units, reorder_units,
             projected_revenue_inr, projected_margin_inr, score, rationale
    """

def score_recommendation(
    forecast: ForecastResult,
    phone: PhoneRecord,
    current_stock: int,
    days_of_cover: float
) -> float:
    """
    Composite financial score used for budget prioritization.
    Higher = higher priority for budget allocation.
    """
```

**Scoring Formula**:
```
score = (projected_margin_inr / cost_inr) × velocity_weight × (1 - stockout_risk_penalty)

where:
  velocity_weight   = min(forecast.predicted_units / avg_category_units, 2.0)
  stockout_risk     = max(0, 1 - days_of_cover / target_cover_days)
  days_of_cover     = current_stock / (forecast.predicted_units / 7)
  target_cover_days = 14
```

---

### 6. EOL Handler (`engine/eol_handler.py`)

**Purpose**: Applies business rules for phones nearing or past end-of-life.

**Interface**:
```python
def classify_eol_phones(
    phones: pd.DataFrame,
    sales_history: pd.DataFrame,
    as_of_date: str
) -> pd.DataFrame:
    """
    Adds eol_action column: 'hold' | 'transfer' | 'markdown'.
    """

def apply_eol_rules(
    recommendations: pd.DataFrame,
    eol_classifications: pd.DataFrame,
    inventory: pd.DataFrame
) -> pd.DataFrame:
    """
    Modifies recommendations per EOL action:
    - hold: set recommended_units = 0 (no new stock)
    - transfer: generate transfer_from / transfer_to entries
    - markdown: flag for price reduction, reduce reorder to 0
    Returns updated recommendations DataFrame.
    """

@dataclass
class EOLClassification:
    phone_id: int
    phone_name: str
    eol_action: str           # 'hold' | 'transfer' | 'markdown'
    weeks_since_peak: int
    sales_decline_pct: float  # % drop from 3-month peak
    capital_at_risk_inr: float
    recommended_markdown_pct: float  # 0 if not markdown
```

**EOL Classification Rules**:
- **Hold**: EOL flag set, sales declining <40%, successor not yet arrived → no new orders
- **Transfer**: EOL flag set, strong sales at some stores, weak at others → move stock from weak to strong
- **Markdown**: EOL flag set, sales declining >40%, high inventory days-on-hand (>30) → price reduction to accelerate sell-through

---

### 7. Budget Enforcer (`engine/budget.py`)

**Purpose**: Ensures total recommendation cost stays within ₹4 crore per planning cycle.

**Interface**:
```python
def enforce_budget(
    recommendations: pd.DataFrame,
    phones: pd.DataFrame,
    budget_inr: float = 40_000_000.0
) -> pd.DataFrame:
    """
    Greedily selects recommendations in descending score order
    until budget is exhausted. Returns trimmed recommendations
    with budget_allocated=True/False per row.
    """

def compute_budget_utilization(
    recommendations: pd.DataFrame,
    phones: pd.DataFrame
) -> BudgetSummary:
    """Returns breakdown of budget usage by tier and store."""

@dataclass
class BudgetSummary:
    total_budget_inr: float
    allocated_inr: float
    remaining_inr: float
    utilization_pct: float
    by_tier: dict[str, float]   # {'budget': X, 'mid': Y, 'premium': Z, 'flagship': W}
    by_store: dict[int, float]  # store_id → allocated INR
    units_dropped_count: int    # recommendations cut due to budget
```

---

### 8. Streamlit Dashboard (`dashboard/app.py`)

**Purpose**: Owner-facing UI showing full financial picture, stock risk, recommendations, and live scenario simulation.

**Interface** (page modules):
```python
# dashboard/pages/overview.py
def render_overview(conn: sqlite3.Connection, run_id: int) -> None:
    """KPI cards + chain-wide budget donut + store map heatmap."""

# dashboard/pages/store_detail.py
def render_store_detail(conn: sqlite3.Connection, store_id: int, run_id: int) -> None:
    """Per-store inventory table, sales trend sparklines, recommendations."""

# dashboard/pages/risk_eol.py
def render_risk_eol(conn: sqlite3.Connection, run_id: int) -> None:
    """EOL phone table with capital at risk, recommended actions."""

# dashboard/pages/financial_impact.py
def render_financial_impact(conn: sqlite3.Connection, run_id: int) -> None:
    """Engine vs baseline comparison bar charts and summary table."""

# dashboard/pages/simulator.py
def render_simulator(conn: sqlite3.Connection) -> None:
    """Live scenario: mark phone as EOL, introduce successor, rerun engine."""
```

---

## Data Models

### Table: `stores`

```python
"""
CREATE TABLE stores (
    store_id        INTEGER PRIMARY KEY,
    store_name      TEXT NOT NULL,
    city            TEXT NOT NULL,
    tier            TEXT NOT NULL,     -- 'metro' | 'tier1' | 'tier2'
    size_sqft       INTEGER,
    monthly_footfall INTEGER,
    region          TEXT NOT NULL,     -- 'north' | 'south' | 'east' | 'west' | 'central'
    latitude        REAL,
    longitude       REAL
)
"""
```

### Table: `phones`

```python
"""
CREATE TABLE phones (
    phone_id        INTEGER PRIMARY KEY,
    brand           TEXT NOT NULL,
    model_name      TEXT NOT NULL,
    sku             TEXT UNIQUE NOT NULL,
    price_tier      TEXT NOT NULL,     -- 'budget' | 'mid' | 'premium' | 'flagship'
    mrp_inr         REAL NOT NULL,
    cost_inr        REAL NOT NULL,     -- wholesale cost (margin = mrp - cost)
    gross_margin_pct REAL NOT NULL,
    launch_date     TEXT NOT NULL,     -- ISO date
    is_eol          INTEGER NOT NULL DEFAULT 0,  -- 0/1
    successor_phone_id INTEGER REFERENCES phones(phone_id)
)
"""
```

**Validation Rules**:
- `cost_inr < mrp_inr` always
- `gross_margin_pct = (mrp_inr - cost_inr) / mrp_inr`
- `price_tier` determines MRP range: budget ₹8k–15k, mid ₹15k–30k, premium ₹30k–60k, flagship ₹60k+

### Table: `inventory`

```python
"""
CREATE TABLE inventory (
    inventory_id    INTEGER PRIMARY KEY,
    store_id        INTEGER NOT NULL REFERENCES stores(store_id),
    phone_id        INTEGER NOT NULL REFERENCES phones(phone_id),
    units_on_hand   INTEGER NOT NULL DEFAULT 0,
    units_in_transit INTEGER NOT NULL DEFAULT 0,
    last_updated    TEXT NOT NULL,     -- ISO datetime
    UNIQUE(store_id, phone_id)
)
"""
```

### Table: `sales_history`

```python
"""
CREATE TABLE sales_history (
    sale_id         INTEGER PRIMARY KEY,
    store_id        INTEGER NOT NULL REFERENCES stores(store_id),
    phone_id        INTEGER NOT NULL REFERENCES phones(phone_id),
    week_start_date TEXT NOT NULL,     -- ISO date (Monday)
    units_sold      INTEGER NOT NULL DEFAULT 0,
    revenue_inr     REAL NOT NULL DEFAULT 0.0,
    INDEX idx_sales_store_phone (store_id, phone_id),
    INDEX idx_sales_date (week_start_date)
)
"""
```

### Table: `weekly_recommendations`

```python
"""
CREATE TABLE weekly_recommendations (
    rec_id              INTEGER PRIMARY KEY,
    run_id              INTEGER NOT NULL REFERENCES plan_runs(run_id),
    store_id            INTEGER NOT NULL REFERENCES stores(store_id),
    phone_id            INTEGER NOT NULL REFERENCES phones(phone_id),
    recommended_units   INTEGER NOT NULL,
    reorder_units       INTEGER NOT NULL,    -- subset to actually order
    projected_revenue_inr REAL,
    projected_margin_inr  REAL,
    score               REAL,
    action_type         TEXT NOT NULL,       -- 'order' | 'hold' | 'transfer_in' | 'transfer_out' | 'markdown'
    transfer_to_store_id INTEGER REFERENCES stores(store_id),
    rationale           TEXT,
    budget_allocated    INTEGER NOT NULL DEFAULT 1,  -- 0/1
    INDEX idx_rec_run (run_id),
    INDEX idx_rec_store (store_id)
)
"""
```

### Table: `plan_runs`

```python
"""
CREATE TABLE plan_runs (
    run_id              INTEGER PRIMARY KEY,
    run_date            TEXT NOT NULL,
    week_start_date     TEXT NOT NULL,
    total_budget_inr    REAL NOT NULL,
    allocated_budget_inr REAL NOT NULL,
    engine_projected_margin_inr  REAL,
    baseline_projected_margin_inr REAL,
    margin_improvement_pct REAL,
    units_recommended   INTEGER,
    run_mode            TEXT DEFAULT 'auto',   -- 'auto' | 'simulation'
    scenario_params     TEXT                   -- JSON blob for simulation params
)
"""
```

### Table: `eol_classifications`

```python
"""
CREATE TABLE eol_classifications (
    eol_id              INTEGER PRIMARY KEY,
    run_id              INTEGER NOT NULL REFERENCES plan_runs(run_id),
    phone_id            INTEGER NOT NULL REFERENCES phones(phone_id),
    eol_action          TEXT NOT NULL,          -- 'hold' | 'transfer' | 'markdown'
    weeks_since_peak    INTEGER,
    sales_decline_pct   REAL,
    capital_at_risk_inr REAL,
    recommended_markdown_pct REAL DEFAULT 0.0,
    INDEX idx_eol_run (run_id)
)
"""
```

### Table: `baseline_comparison`

```python
"""
CREATE TABLE baseline_comparison (
    comparison_id               INTEGER PRIMARY KEY,
    run_id                      INTEGER NOT NULL REFERENCES plan_runs(run_id),
    engine_total_cost_inr       REAL,
    baseline_total_cost_inr     REAL,
    engine_projected_revenue_inr  REAL,
    baseline_projected_revenue_inr REAL,
    engine_projected_margin_inr   REAL,
    baseline_projected_margin_inr REAL,
    margin_improvement_pct      REAL,
    units_reallocated           INTEGER,
    stores_improved             INTEGER
)
"""
```

---

## Algorithmic Pseudocode

### Main Weekly Planning Pipeline

```python
def run_weekly_plan(
    db_path: str,
    week_start_date: str,
    budget_inr: float = 40_000_000.0,
    mode: str = "auto",
    scenario_params: dict = None
) -> int:
    """
    Orchestrates the full planning pipeline.
    Returns run_id of the created plan.

    Preconditions:
      - db_path points to an initialized SQLite database
      - week_start_date is a valid ISO Monday date
      - budget_inr > 0
      - sales_history has at least 4 weeks of data

    Postconditions:
      - weekly_recommendations table has fresh rows for this run_id
      - plan_runs table has one new row with financial summary
      - baseline_comparison table has one new row for this run_id

    Loop Invariants (budget enforcement loop):
      - sum(allocated_cost) <= budget_inr at every iteration
      - recommendations are processed in descending score order
    """
```

```python
# Step 1: Load data
conn        = get_connection(db_path)
sales       = load_sales_history(conn, weeks_back=12)
inventory   = load_inventory(conn)
phones      = load_phones(conn)

# Step 2: Forecast
forecasts   = compute_all_forecasts(sales, as_of_date=week_start_date)

# Step 3: Raw recommendations
raw_recs    = generate_recommendations(forecasts, inventory, phones, week_start_date)

# Step 4: EOL classification and rule application
eol_classes = classify_eol_phones(phones, sales, week_start_date)
recs        = apply_eol_rules(raw_recs, eol_classes, inventory)

# Step 5: Budget enforcement (greedy by score descending)
recs        = enforce_budget(recs, phones, budget_inr)

# Step 6: Baseline comparison
baseline    = compute_baseline(sales, week_start_date, budget_inr)
comparison  = compare_to_baseline(recs, baseline, phones)

# Step 7: Persist
run_id      = persist_run(conn, recs, eol_classes, comparison,
                           week_start_date, budget_inr, mode, scenario_params)
return run_id
```

---

### Weighted Moving Average Forecast

```python
def compute_forecast(sales_history, store_id, phone_id, as_of_date, lookback_weeks=8):
    """
    Preconditions:
      - sales_history contains rows for (store_id, phone_id)
      - lookback_weeks >= 2
      - as_of_date is a valid ISO date string

    Postconditions:
      - predicted_units >= 0.0
      - lower_bound <= predicted_units <= upper_bound
      - confidence in [0.0, 1.0]

    Algorithm:
      weights[i] = i + 1   for i in range(lookback_weeks)   # recent weeks weighted higher
      predicted  = sum(units[i] * weights[i]) / sum(weights)
      trend      = linregress(week_index, units).slope
      adjusted   = predicted + trend * 1  # project one week forward
      confidence = min(actual_weeks / lookback_weeks, 1.0)
      std_dev    = stdev(units) if len(units) > 1 else 0
      lower      = max(0, adjusted - 1.645 * std_dev)   # 90% CI
      upper      = adjusted + 1.645 * std_dev
    """
```

---

### EOL Classification Algorithm

```python
def classify_eol_phones(phones, sales_history, as_of_date):
    """
    Preconditions:
      - phones DataFrame has is_eol column
      - sales_history spans at least 12 weeks

    Postconditions:
      - Every phone with is_eol=1 has exactly one classification
      - eol_action in {'hold', 'transfer', 'markdown'}

    For each phone where is_eol == 1:
      recent_4w_sales  = sum of units_sold in last 4 weeks
      peak_4w_sales    = max(sum of units_sold in any 4-week window, last 12 weeks)
      decline_pct      = (peak_4w_sales - recent_4w_sales) / peak_4w_sales

      IF decline_pct < 0.40:
        action = 'hold'           # still selling, just stop reordering

      ELIF store_variance_coefficient(phone) > 0.5:
        action = 'transfer'       # high variance = some stores have stock, others need it

      ELSE:
        action = 'markdown'       # declining everywhere, liquidate

      capital_at_risk = sum(inventory.units_on_hand * phone.cost_inr)
                        for all stores carrying this phone
    """
```

---

### Budget Enforcement (Greedy Knapsack)

```python
def enforce_budget(recommendations, phones, budget_inr):
    """
    Preconditions:
      - recommendations has columns: rec_id, phone_id, reorder_units, score
      - phones has cost_inr
      - budget_inr > 0

    Postconditions:
      - sum(allocated_cost) <= budget_inr
      - Items selected in descending score order (greedy)
      - budget_allocated = 1 for selected, 0 for dropped

    Loop Invariant:
      - At each iteration: running_total <= budget_inr

    Algorithm:
      recs_sorted  = recommendations.sort_values('score', ascending=False)
      running_total = 0.0

      FOR each rec in recs_sorted:
        item_cost = rec.reorder_units * phones[rec.phone_id].cost_inr
        IF running_total + item_cost <= budget_inr:
          rec.budget_allocated = 1
          running_total += item_cost
        ELSE:
          # Try partial allocation
          affordable_units = floor((budget_inr - running_total) / phones[rec.phone_id].cost_inr)
          IF affordable_units > 0:
            rec.reorder_units = affordable_units
            rec.budget_allocated = 1
            running_total += affordable_units * phones[rec.phone_id].cost_inr
          ELSE:
            rec.budget_allocated = 0
      END FOR
    """
```

---

### Baseline Comparison

```python
def compute_baseline(sales_history, as_of_date, budget_inr):
    """
    Naive baseline: for each (store, phone), recommend last month's
    average weekly sales, scaled to fit within budget_inr.

    Preconditions:
      - sales_history has at least 4 weeks prior to as_of_date
      - budget_inr > 0

    Postconditions:
      - Returns DataFrame with same schema as engine recommendations
      - Total cost of baseline <= budget_inr (pro-rated if over)
      - Every (store, phone) pair present in last month appears in output

    Algorithm:
      last_month_weeks = sales 4 weeks before as_of_date
      avg_weekly       = last_month_weeks.groupby([store_id, phone_id]).units_sold.mean()
      base_recs        = round(avg_weekly).clip(lower=0)

      # Scale to budget
      total_cost       = sum(base_recs * phone.cost_inr)
      IF total_cost > budget_inr:
        scale_factor   = budget_inr / total_cost
        base_recs      = floor(base_recs * scale_factor)
    """
```

---

### Composite Recommendation Score

```python
def score_recommendation(forecast, phone, current_stock, days_of_cover):
    """
    Preconditions:
      - forecast.predicted_units >= 0
      - phone.mrp_inr > phone.cost_inr
      - days_of_cover >= 0

    Postconditions:
      - score >= 0.0
      - Higher score = higher priority for budget allocation

    Formula:
      gross_margin_inr  = (phone.mrp_inr - phone.cost_inr) * forecast.predicted_units
      cost_inr          = phone.cost_inr * max(forecast.predicted_units - current_stock, 0)

      IF cost_inr == 0:
        return 0.0     # no reorder needed

      roi               = gross_margin_inr / cost_inr
      velocity_weight   = min(forecast.predicted_units / category_avg_units, 2.0)
      stockout_risk     = max(0.0, 1.0 - days_of_cover / 14.0)
      score             = roi * velocity_weight * (1.0 + stockout_risk)
    """
```

---

## Key Functions with Formal Specifications

### `generate_sales_history()`

```python
def generate_sales_history(
    stores: pd.DataFrame,
    phones: pd.DataFrame,
    start_date: str = "2024-01-01",
    weeks: int = 52,
    seed: int = 42
) -> pd.DataFrame:
```

**Preconditions:**
- `len(stores) == 25` and `len(phones) == 60`
- `start_date` is a valid ISO date string representing a Monday
- `weeks >= 12` (minimum for forecasting)
- `seed` is a non-negative integer

**Postconditions:**
- Returns DataFrame with columns: `[store_id, phone_id, week_start_date, units_sold, revenue_inr]`
- `len(result) == 25 * 60 * weeks` (one row per store-phone-week)
- `result.units_sold >= 0` for all rows
- `result.revenue_inr == result.units_sold * phone.mrp_inr` for all rows
- EOL phones have monotonically non-increasing sales trend over last 12 weeks
- Festival weeks (Diwali, Ugadi, Dasara) have `units_sold` 1.5–3× the 4-week average

**Loop Invariants (generation loop over weeks):**
- All generated weeks are chronologically ordered
- Each week's sales for EOL phones ≤ previous week's sales (on average)

---

### `enforce_budget()`

```python
def enforce_budget(
    recommendations: pd.DataFrame,
    phones: pd.DataFrame,
    budget_inr: float = 40_000_000.0
) -> pd.DataFrame:
```

**Preconditions:**
- `recommendations` has non-null `score`, `reorder_units`, `phone_id` columns
- `phones` has `cost_inr > 0` for all rows
- `budget_inr > 0`

**Postconditions:**
- `sum(result[result.budget_allocated==1].reorder_units * phone.cost_inr) <= budget_inr`
- Items with higher `score` are preferred over items with lower `score`
- `result.budget_allocated` is exactly `{0, 1}` (no partial allocation flag; partial units are reflected in `reorder_units`)
- Input row count equals output row count (no rows dropped, just flagged)

**Loop Invariants:**
- `running_total <= budget_inr` at every iteration
- Recommendations processed in strictly descending `score` order

---

### `classify_eol_phones()`

```python
def classify_eol_phones(
    phones: pd.DataFrame,
    sales_history: pd.DataFrame,
    as_of_date: str
) -> pd.DataFrame:
```

**Preconditions:**
- `phones` has `is_eol` column with values in `{0, 1}`
- `sales_history` spans ≥ 12 weeks before `as_of_date`
- At least one phone has `is_eol == 1`

**Postconditions:**
- Result contains one row per EOL phone
- `eol_action` ∈ `{'hold', 'transfer', 'markdown'}` for every row
- `capital_at_risk_inr >= 0` for all rows
- `recommended_markdown_pct == 0.0` for rows where `eol_action != 'markdown'`
- `recommended_markdown_pct ∈ [0.1, 0.5]` for rows where `eol_action == 'markdown'`

---

### `compare_to_baseline()`

```python
def compare_to_baseline(
    recommendations: pd.DataFrame,
    baseline: pd.DataFrame,
    phones: pd.DataFrame
) -> ComparisonResult:
```

**Preconditions:**
- `recommendations` and `baseline` have identical column schemas
- Both are filtered to `budget_allocated == 1`
- `phones` contains cost and margin data for all referenced `phone_id`s

**Postconditions:**
- `result.margin_improvement_pct = (engine_margin - baseline_margin) / baseline_margin * 100`
- If `baseline_projected_margin_inr == 0`, `margin_improvement_pct = 0.0` (no division by zero)
- `result.units_reallocated >= 0`
- `result.stores_improved >= 0` and `<= 25`

---

## Error Handling

### Scenario 1: Insufficient Sales History

**Condition**: Fewer than 4 weeks of data exist for a (store, phone) pair at forecast time.
**Response**: `compute_forecast()` returns a `ForecastResult` with `predicted_units = 0.0`, `confidence = 0.0`, and logs a `WARNING`.
**Recovery**: Recommender skips this pair (score = 0, no reorder generated). The pair appears in output with `action_type = 'hold'` and `rationale = 'insufficient_history'`.

### Scenario 2: Budget Fully Exhausted Before All Stores Served

**Condition**: Budget is consumed before all high-scoring recommendations are fulfilled.
**Response**: `enforce_budget()` sets `budget_allocated = 0` for remaining rows. Dashboard shows a "Budget Gap" alert listing under-served stores.
**Recovery**: Operator can adjust budget in simulator; system reruns enforcement in memory without writing to DB.

### Scenario 3: EOL Phone Has Zero Inventory Chain-Wide

**Condition**: `classify_eol_phones()` finds an EOL phone with `capital_at_risk_inr == 0`.
**Response**: Phone is classified as `'hold'` (nothing to transfer or mark down). No recommendation generated.
**Recovery**: Phone is excluded from EOL risk table in dashboard.

### Scenario 4: Database Not Initialized

**Condition**: `get_connection()` called before `seed_database()`.
**Response**: `init_db()` auto-invoked, tables created. A `UserWarning` is emitted.
**Recovery**: System proceeds; historical data will be absent so forecasts return zero with `confidence = 0.0`.

### Scenario 5: Live Scenario — Flagship Replacement

**Condition**: During dashboard simulation, user marks Phone A as EOL and introduces Phone B as successor.
**Response**: `render_simulator()` calls `run_weekly_plan(mode='simulation', scenario_params={...})` with overridden phone catalog. Results written to `plan_runs` with `run_mode='simulation'` and displayed in a comparison panel.
**Recovery**: Simulation does not overwrite any `run_mode='auto'` rows; can be discarded without side effects.

---

## Testing Strategy

### Unit Testing Approach

Each engine module has a dedicated test file under `tests/`. Tests use small in-memory DataFrames and a fixture SQLite database seeded with `seed=0` for reproducibility.

```python
# tests/conftest.py
@pytest.fixture
def small_db(tmp_path):
    """Creates a minimal SQLite DB with 3 stores, 5 phones, 8 weeks of history."""
    ...

@pytest.fixture
def sample_sales_df():
    """Returns a 120-row DataFrame (3 stores × 5 phones × 8 weeks)."""
    ...
```

Key unit test areas:
- `test_forecaster.py`: weighted average correctness, trend direction, confidence bounds
- `test_budget.py`: budget never exceeded, greedy order preserved, partial allocation
- `test_eol_handler.py`: all three action classifications triggered correctly
- `test_baseline.py`: baseline never exceeds budget, matches last-month average
- `test_recommender.py`: score formula, zero-reorder when stock > forecast

### Property-Based Testing Approach

**Property Test Library**: `hypothesis`

```python
# tests/test_properties.py

from hypothesis import given, strategies as st
import pandas as pd

@given(
    budget=st.floats(min_value=1_000.0, max_value=100_000_000.0),
    n_recs=st.integers(min_value=1, max_value=500)
)
def test_budget_never_exceeded(budget, n_recs):
    """Property: enforce_budget output cost always <= budget_inr."""
    recs = generate_random_recommendations(n_recs)
    phones = generate_random_phones()
    result = enforce_budget(recs, phones, budget)
    allocated = result[result.budget_allocated == 1]
    total_cost = (allocated.reorder_units * allocated.phone_id.map(phones.cost_inr)).sum()
    assert total_cost <= budget + 1e-6   # float tolerance

@given(weeks=st.integers(min_value=2, max_value=52))
def test_forecast_units_nonnegative(weeks):
    """Property: predicted_units always >= 0 regardless of input history."""
    ...

@given(decline_pct=st.floats(min_value=0.0, max_value=1.0))
def test_eol_action_deterministic(decline_pct):
    """Property: same decline_pct + variance always produces same eol_action."""
    ...
```

### Integration Testing Approach

```python
# tests/test_integration.py

def test_full_pipeline_run(small_db):
    """
    End-to-end: seed → forecast → recommend → eol → budget → persist.
    Asserts: run_id returned, weekly_recommendations populated,
             total allocated cost <= budget, baseline comparison present.
    """

def test_simulation_does_not_corrupt_auto_runs(small_db):
    """
    Asserts simulation writes do not overwrite run_mode='auto' rows.
    """

def test_baseline_always_underperforms_engine(small_db):
    """
    Asserts engine margin >= baseline margin across 5 different week seeds.
    (Statistical property, not guaranteed for every single week.)
    """
```

---

## Performance Considerations

- **Data volume**: 25 stores × 60 phones × 52 weeks = 78,000 sales rows. All Pandas operations complete in < 2 seconds on a mid-range laptop.
- **Forecast vectorization**: `compute_all_forecasts()` uses `groupby().apply()` rather than a Python loop over 1,500 pairs. Target runtime < 500ms.
- **SQLite indexes**: `sales_history(store_id, phone_id)` and `sales_history(week_start_date)` are critical for history-loading queries.
- **Dashboard caching**: Streamlit `@st.cache_data(ttl=300)` applied to all DB read functions. Dashboard loads in < 3 seconds.
- **Budget enforcement**: O(n log n) sort + O(n) greedy scan over ≤ 1,500 recommendations — negligible.

---

## Security Considerations

- **SQL injection**: All DB queries use parameterized statements via `sqlite3` placeholders (`?`). No f-string query construction.
- **Seed reproducibility**: Fixed `seed=42` for all random generation; documented so assessors can reproduce results exactly.
- **Simulation isolation**: Simulation runs are written with `run_mode='simulation'` and never modify `phones.is_eol` in the database — only in-memory DataFrames are mutated during a simulation run.
- **Input validation**: `week_start_date` validated as ISO format and Monday before any DB write. `budget_inr` clamped to `[1_000, 1_000_000_000]`.

---

## Dependencies

| Package | Version | Purpose |
|---|---|---|
| `pandas` | `>=2.1` | Data manipulation and aggregation |
| `numpy` | `>=1.26` | Numerical operations, random generation |
| `scipy` | `>=1.11` | `linregress` for trend estimation |
| `streamlit` | `>=1.32` | Dashboard UI framework |
| `plotly` | `>=5.19` | Interactive charts |
| `hypothesis` | `>=6.100` | Property-based testing |
| `pytest` | `>=8.0` | Test runner |
| `pytest-cov` | `>=4.1` | Coverage reporting |

All packages installable via `pip install -r requirements.txt`. No external services or internet access required at runtime.

---

## File Structure

```
mobimart/
├── data/
│   ├── seed.py              # Master data + sales history generator
│   └── exports/             # Optional CSV snapshots
├── db/
│   ├── schema.py            # DDL + connection helpers
│   └── mobimart.db          # SQLite database (generated)
├── engine/
│   ├── __init__.py
│   ├── forecaster.py        # Weighted MA + trend forecast
│   ├── baseline.py          # Last-month naive baseline
│   ├── recommender.py       # Core scoring + recommendation generation
│   ├── eol_handler.py       # EOL classification and rule application
│   ├── budget.py            # Greedy budget enforcement
│   └── output.py            # DB persistence helpers
├── dashboard/
│   ├── app.py               # Streamlit entry point + navigation
│   └── pages/
│       ├── overview.py      # Chain-wide KPI view
│       ├── store_detail.py  # Per-store drill-down
│       ├── risk_eol.py      # EOL and capital-at-risk view
│       ├── financial_impact.py  # Engine vs baseline comparison
│       └── simulator.py     # Live scenario simulation
├── tests/
│   ├── conftest.py          # Shared fixtures
│   ├── test_forecaster.py
│   ├── test_baseline.py
│   ├── test_recommender.py
│   ├── test_eol_handler.py
│   ├── test_budget.py
│   ├── test_properties.py   # Hypothesis property tests
│   └── test_integration.py
├── requirements.txt
└── README.md
```

---

## Correctness Properties

The following properties must hold for every planning cycle. They are verified by the `tests/test_properties.py` suite using `hypothesis`.

### Property 1: Budget Invariant
```
∀ recommendations R, budget B > 0:
  let allocated = enforce_budget(R, phones, B)
  sum(r.reorder_units × phones[r.phone_id].cost_inr
      for r in allocated if r.budget_allocated == 1) ≤ B
```
No allocation of stock may ever cause the total committed spend to exceed the ₹4 crore budget cap.

### Property 2: Non-Negative Forecast
```
∀ sales_history H, store s, phone p, date d:
  compute_forecast(H, s, p, d).predicted_units ≥ 0.0
```
Negative demand is physically impossible; the forecaster must clamp to zero.

### Property 3: EOL Action Determinism
```
∀ decline_pct ∈ [0, 1], variance_coeff ∈ [0, ∞):
  classify_eol(decline_pct, variance_coeff) is a pure function —
  same inputs always produce the same eol_action ∈ {'hold', 'transfer', 'markdown'}
```

### Property 4: Baseline Budget Compliance
```
∀ sales_history H, budget B > 0:
  let baseline = compute_baseline(H, as_of_date, B)
  sum(b.reorder_units × phones[b.phone_id].cost_inr for b in baseline) ≤ B
```
The naive baseline must also respect the same budget ceiling after its pro-rata scaling step.

### Property 5: Greedy Score Ordering
```
∀ recommendation sets R:
  let allocated = [r for r in enforce_budget(R, ...) if r.budget_allocated == 1]
  let dropped   = [r for r in enforce_budget(R, ...) if r.budget_allocated == 0]
  min(r.score for r in allocated) ≥ max(r.score for r in dropped)
  (when both sets are non-empty)
```
No lower-scoring recommendation may be allocated while a higher-scoring one is dropped.

### Property 6: EOL Markdown Range
```
∀ phone p classified as EOL:
  if eol_action == 'markdown':
    recommended_markdown_pct ∈ [0.10, 0.50]
  else:
    recommended_markdown_pct == 0.0
```

### Property 7: Transfer Conservation
```
∀ phone p with eol_action == 'transfer':
  sum(r.reorder_units for r where action_type == 'transfer_in'  and phone_id == p) ==
  sum(r.reorder_units for r where action_type == 'transfer_out' and phone_id == p)
```
Transfers must be zero-sum: inventory moved out of one store equals inventory arriving at another. No new units are ordered for a transfer action.

### Property 8: Seed Reproducibility
```
generate_sales_history(stores, phones, start_date, weeks, seed=42) called twice
→ both results are byte-for-byte identical DataFrames
```

### Property 9: Festival Week Sales Spike
```
For week_start_date ∈ {Diwali week, Ugadi week, Dasara week}:
  mean(units_sold in festival_week) ≥ 1.5 × mean(units_sold in surrounding 4 weeks)
```

### Property 10: Engine Outperforms Baseline
```
Across 5 different planning week seeds:
  compare_to_baseline(engine_recs, baseline_recs, phones).margin_improvement_pct > 0
  (holds in aggregate; individual weeks may be neutral but not negative on average)
```

---

## Dashboard: Page-by-Page Specification

### Page 1: Overview (Chain-Wide)

KPI cards (top row):
- Total inventory value (₹ crore)
- Budget allocated this week (₹ / ₹4Cr)
- Projected margin improvement vs baseline (%)
- EOL phones with capital at risk (count + ₹)

Charts:
- Donut: budget allocation by price tier
- Choropleth / scatter map (Plotly): Karnataka map with store markers sized by inventory value, colored by stockout risk
- Bar chart: top 10 phones by revenue contribution this week

---

### Page 2: Store Detail

Sidebar selector: store dropdown (25 stores)

Per-store view:
- Table: all phone models carried, with columns — current stock, forecast demand, recommended order, projected margin
- Sparkline per phone: last 8 weeks sales trend
- Highlight: phones at stockout risk (< 3 days cover) in red

---

### Page 3: Risk & EOL

Table: EOL phones with columns — phone name, action (hold / transfer / markdown), capital at risk (₹), decline % from peak, recommended markdown %

Filters: by action type, by capital threshold

Summary: total capital at risk across all EOL phones

---

### Page 4: Financial Impact

Engine vs Baseline comparison:
- Side-by-side bar: projected gross margin (₹)
- Side-by-side bar: total units recommended
- Table: per-store margin delta (engine - baseline)
- Summary sentence: "Engine reallocates X units across Y stores for ₹Z additional margin"

---

### Page 5: Live Scenario Simulator

Controls:
- Multi-select: "Mark phone(s) as EOL"
- Select: "Introduce successor phone" (with MRP input)
- Slider: "Adjust budget (₹ crore)"
- Button: "Run Simulation"

Output:
- Side-by-side comparison panel: current plan vs simulated plan
- Delta table: which stores gain/lose stock, margin impact
- Simulation is not saved unless user clicks "Commit Simulation as Plan"
