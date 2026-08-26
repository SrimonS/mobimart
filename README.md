# MobiMart — Inventory Planning System

**Assignment B — The Mobile Retail Chain**
Mirai Labs Technical Assessment · Zutawa Studios

---

## What it does

MobiMart is a weekly inventory planning system for a chain of 25 mobile stores across Karnataka.

It answers one question: **What phones should be sent to which stores, how many units, and why is that financially better than doing nothing?**

- 25 stores across Karnataka (Bengaluru ×12, Mysuru ×4, Hubballi ×3, Mangaluru, Belagavi, Davangere, Shivamogga, Tumakuru, Vijayapura)
- 55 phone models across budget / mid / premium / flagship tiers
- 52 weeks of synthetic sales history with realistic patterns
- Weekly recommendations scored by financial value (ROI × velocity × stockout risk)
- ₹4 crore weekly inventory budget enforced via greedy allocation
- 9 EOL phones handled via hold / transfer / markdown rules
- On the generated synthetic dataset, the engine achieves a projected gross-margin improvement of approximately 48% over the naive baseline
- Live scenario simulator (mark EOL, introduce successor, adjust budget)

---

## Synthetic Data Realism

The generator models different store profiles based on city tier, location type, and monthly footfall:

- **Metro stores (Bengaluru)** have a higher demand multiplier for premium and flagship phones
- **Tier-1 stores (Mysuru, Hubballi)** are balanced across mid and premium
- **Tier-2 stores (Mangaluru, Vijayapura etc.)** have higher demand for budget phones

Sales patterns include:
- **Festive spikes** — Diwali (2.8×), Ugadi (2.0×), Dasara (1.8×), Independence Day (1.5×), New Year (1.6×)
- **New model cannibalisation** — when a successor phone launches mid-history, its predecessor's sales decay progressively (up to 75% reduction over 16 weeks) while the successor ramps up from 10% to full demand
- **EOL decline** — end-of-life phones experience monotonically declining demand over the last 24 weeks of history (down to 20% of peak)
- **Store-level popularity variation** — each store has a unique random popularity factor (0.5–2.0×) per phone model

---

## How the margin improvement is calculated

```
Engine gross margin         = sum of (mrp - cost) × forecast_units
                              for all budget-allocated recommendations

Baseline gross margin       = same formula applied to naive
                              last-month-average recommendations

Improvement %               = (Engine margin - Baseline margin)
                              / Baseline margin × 100
```

This is a **projected margin** based on forecast demand — not historical backtesting. It represents the expected gross profit if the forecasts materialise. The scorecard on the Financial Impact page shows the full breakdown across 8 metrics.

---

## Project structure

```
mobimart/
├── data/
│   └── seed.py              ← generates all master data + 52 weeks of sales
├── db/
│   ├── schema.py            ← 9 SQLite table definitions
│   └── mobimart.db          ← generated database (after seeding)
├── engine/
│   ├── forecaster.py        ← weighted moving average + trend forecast
│   ├── recommender.py       ← recommendation generation + scoring
│   ├── eol_handler.py       ← EOL classification (hold/transfer/markdown)
│   ├── budget.py            ← greedy budget enforcement (₹4 crore cap)
│   ├── baseline.py          ← naive baseline + comparison
│   ├── scorecard.py         ← 8-metric scorecard
│   ├── output.py            ← DB persistence helpers
│   └── pipeline.py          ← full planning pipeline orchestrator
├── dashboard/
│   ├── app.py               ← Streamlit entry point
│   └── components/
│       ├── overview.py      ← chain-wide KPIs + map + budget donut
│       ├── store_detail.py  ← per-store drill-down + sales trends
│       ├── risk_eol.py      ← EOL capital at risk table
│       ├── financial_impact.py ← engine vs baseline + scorecard
│       └── simulator.py     ← live scenario simulation
├── tests/                   ← 57 pytest tests
├── requirements.txt
└── README.md
```

---

## Quick start

### 1. Install dependencies

```bash
pip install pandas numpy scipy streamlit plotly hypothesis pytest pytest-cov
```

### 2. Seed the database

```bash
python -m data.seed
```

Generates 25 stores, 55 phone models, 52 weeks of sales history (~71,500 rows), and initial inventory — all reproducible with `seed=42`.

### 3. Run the planning engine

```bash
python -m engine.pipeline
```

Output example:
```
[pipeline] Planning week: 2026-01-05
[pipeline] Engine margin: ₹8,329,443  |  Baseline margin: ₹5,867,488  |  Improvement: +48%
[✓] Stockout Rate: engine=13.38%  baseline=18.07%
[✓] Markdown Loss: engine=₹0  baseline=₹138,316
[pipeline] Done. run_id = 1
```

### 4. Launch the dashboard

```bash
python -m streamlit run dashboard/app.py
```

Open http://localhost:8501

### 5. Run the tests

```bash
python -m pytest tests/ -v
```

57 tests pass including property-based tests with `hypothesis`.

---

## How the engine works

### Forecasting (engine/forecaster.py)

Uses a **weighted moving average** over the last 8 weeks. Recent weeks receive higher weights (week 8 gets weight 8, week 1 gets weight 1). A linear trend from `scipy.stats.linregress` adjusts the forecast up or down based on whether sales are increasing or declining.

Each forecast includes a 90% confidence interval calculated from the standard deviation of residuals (z = 1.645). Confidence score reflects data availability — full 8 weeks = 1.0, fewer weeks = proportionally lower.

### Scoring (engine/recommender.py)

Each potential reorder is scored:

```
score = ROI × velocity_weight × (1 + stockout_risk)

ROI              = projected_margin / reorder_cost
velocity_weight  = min(forecast / category_avg, 2.0)
stockout_risk    = max(0, 1 - days_of_cover / 14)
```

Higher score = higher financial return per rupee spent = gets budget first.

### Budget enforcement (engine/budget.py)

Greedy allocation: sort all recommendations by score descending, allocate until ₹4 crore is exhausted. Partial allocation is applied to the last item that cannot be fully funded.

Note: this is a greedy approximation, not a pure 0/1 knapsack. Partial allocation is allowed, which means the problem is a fractional knapsack variant. The true 0/1 knapsack (no partial allocation) is NP-hard — greedy gives near-optimal results in O(n log n).

### EOL handling (engine/eol_handler.py)

For phones marked `is_eol=1`:
- **Hold** — sales declining < 40% from 12-week rolling peak → stop new orders
- **Transfer** — coefficient of variation across stores > 0.5 → move stock from low-selling to high-selling stores
- **Markdown** — sales declining > 40% everywhere → price reduction 10–50% scaled to decline severity

### Baseline (engine/baseline.py)

Naive baseline: average weekly units sold in the previous 4 weeks, scaled proportionally to fit the ₹4 crore budget. No forecasting, no scoring, no EOL handling.

---

## Scorecard metrics

| Metric | What it measures |
|---|---|
| Gross Margin | Projected profit (₹) |
| Margin Improvement % | How much better than baseline |
| Avg Weeks of Cover | How many weeks of stock stores have |
| Stockout Rate | % of store-phone pairs at risk of running out |
| Dead-Stock % | % of inventory with zero sales last 4 weeks |
| Markdown Loss | Capital at risk in EOL phones classified as markdown |
| Capital Turns | Annualised revenue / inventory value |
| Budget Utilisation | % of ₹4 crore cap used |

---

## Dashboard pages

| Page | What you see |
|---|---|
| Overview | Chain-wide KPIs, budget donut by tier, Karnataka store map, 4-week trend, top 10 phones |
| Store Detail | Per-store recommendations table, sales trend sparklines, stockout alerts |
| Risk & EOL | EOL phones with capital at risk, filterable by action type |
| Financial Impact | Engine vs baseline comparison, 8-metric scorecard |
| Simulator | Mark phones EOL, add new model, adjust budget, run scenario, compare vs current plan |

---

## Defense preparation

**"How did you calculate the 42-48% improvement?"**
Engine margin minus baseline margin, divided by baseline margin, times 100. Both use the same forecast demand and phone margins. The Financial Impact page shows the exact rupee figures.

**"Why weighted moving average?"**
Interpretable, reliable with 12 months of data, and recent weeks matter more than old weeks. More complex models (ARIMA, Prophet) require more tuning and are harder to explain.

**"Why greedy for budget?"**
The problem allows partial allocation making it a fractional knapsack — greedy is provably optimal for fractional knapsack. It runs in O(n log n) and is easy to explain: fund the highest-return items first.

**"What is the 90% confidence interval?"**
For each forecast: lower = max(0, prediction - 1.645 × std_dev), upper = prediction + 1.645 × std_dev. The z-score 1.645 corresponds to 90% of a normal distribution. It shows the plausible range of demand, not a guarantee.

**"Scenario: successor flagship launches in 10 days, you hold 42 units across 9 stores"**
Open Simulator → mark old phone as EOL → add new model with its MRP → click Run Simulation → the engine stops ordering the old model, applies EOL rules to existing stock, and generates recommendations for the new model.
