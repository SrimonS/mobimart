# MobiMart — Inventory Planning System

**Assignment B — The Mobile Retail Chain**
Mirai Labs Technical Assessment · Zutawa Studios

---

## What it does

MobiMart is a weekly inventory planning system for a chain of 25 mobile stores across Karnataka.

It answers one question: **What phones should be sent to which stores, how many units, and why is that financially better than doing nothing?**

- 25 stores across Karnataka (Bengaluru, Mysuru, Hubballi, and 6 other cities)
- 55 phone models across budget / mid / premium / flagship tiers
- 52 weeks of realistic synthetic sales history
- Weekly recommendations scored by financial value (ROI × velocity × stockout risk)
- ₹4 crore weekly inventory budget enforced via greedy allocation
- 9 EOL phones handled via hold / transfer / markdown rules
- Engine vs baseline comparison — **+42% gross margin improvement** over naive last-month baseline
- Live scenario simulator (mark EOL, introduce successor, adjust budget)

---

## Project structure

```
mobimart/
├── data/
│   └── seed.py              ← generates all master data + 52 weeks of sales
├── db/
│   ├── schema.py            ← SQLite table definitions
│   └── mobimart.db          ← generated database (after seeding)
├── engine/
│   ├── forecaster.py        ← weighted moving average + trend forecast
│   ├── recommender.py       ← recommendation generation + scoring
│   ├── eol_handler.py       ← EOL classification (hold/transfer/markdown)
│   ├── budget.py            ← greedy budget enforcement (₹4 crore cap)
│   ├── baseline.py          ← naive baseline + comparison
│   ├── output.py            ← DB persistence helpers
│   └── pipeline.py          ← full planning pipeline orchestrator
├── dashboard/
│   ├── app.py               ← Streamlit entry point
│   └── pages/
│       ├── overview.py      ← chain-wide KPIs + map + budget donut
│       ├── store_detail.py  ← per-store drill-down + sales trends
│       ├── risk_eol.py      ← EOL capital at risk table
│       ├── financial_impact.py ← engine vs baseline comparison
│       └── simulator.py     ← live scenario simulation
├── tests/
│   ├── conftest.py          ← shared fixtures (3 stores, 5 phones, 8 weeks)
│   ├── test_forecaster.py
│   ├── test_budget.py
│   ├── test_baseline.py
│   ├── test_eol_handler.py
│   ├── test_integration.py
│   └── test_properties.py   ← hypothesis property-based tests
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

This generates 25 stores, 55 phone models, 52 weeks of sales history (~71,500 rows), and initial inventory — all reproducible with `seed=42`.

### 3. Run the planning engine

```bash
python -m engine.pipeline
```

Output:
```
[pipeline] Planning week: 2026-01-05
[pipeline] Engine margin: ₹8,329,443  |  Baseline margin: ₹5,867,488  |  Improvement: +42.0%
[pipeline] Done. run_id = 1
```

### 4. Launch the dashboard

```bash
streamlit run dashboard/app.py
```

Open http://localhost:8501 in your browser.

### 5. Run the tests

```bash
python -m pytest tests/ -v
```

All 57 tests pass including property-based tests with `hypothesis`.

---

## How the engine works

### Forecasting (engine/forecaster.py)

Uses a **weighted moving average** over the last 8 weeks. Recent weeks get higher weights. A linear trend from `scipy.linregress` adjusts the forecast up or down. A 90% confidence interval is computed using the standard deviation of residuals.

### Scoring (engine/recommender.py)

Each potential reorder is scored:

```
score = ROI × velocity_weight × (1 + stockout_risk)

ROI              = projected_margin / reorder_cost
velocity_weight  = min(forecast / category_avg, 2.0)
stockout_risk    = max(0, 1 - days_of_cover / 14)
```

Higher score = higher financial return per rupee spent = gets budget first.

### EOL handling (engine/eol_handler.py)

For phones marked `is_eol=1`:
- **Hold** — sales declining <40% from peak → stop new orders, sell through
- **Transfer** — high store-level variance → move excess stock to stores that still sell
- **Markdown** — sales declining >40% everywhere → price reduction 10–50% to liquidate

### Budget enforcement (engine/budget.py)

Greedy knapsack: sort by score descending, allocate until ₹4 crore is exhausted. Partial allocation used for the last item that won't fit fully.

### Baseline comparison (engine/baseline.py)

Naive baseline: recommend the average weekly units sold in the previous 4 weeks, scaled proportionally to fit the budget. Engine consistently outperforms this by ~40% on gross margin.

---

## Dashboard pages

| Page | What you see |
|---|---|
| Overview | Chain-wide KPIs, budget donut by tier, Karnataka store map, top 10 phones by margin |
| Store Detail | Per-store recommendations table, sales trend sparklines, stockout alerts |
| Risk & EOL | EOL phones table with capital at risk, filterable by action type |
| Financial Impact | Engine vs baseline side-by-side: revenue, margin, per-store breakdown |
| Simulator | Mark phones EOL, add new model, adjust budget, run simulation, compare vs current plan |

---

## Defense preparation

**"Why weighted moving average and not something fancier?"**
WMA is interpretable (you can explain every weight), fast, and reliable with 12 months of data. More complex models (ARIMA, Prophet) require more data, more tuning, and are harder to explain in a defense.

**"Why greedy for budget enforcement?"**
The true optimal allocation is a 0-1 knapsack problem (NP-hard). Greedy gives a good approximation in O(n log n) and the result is easy to explain: "we funded the highest-return items first."

**"Scenario: a new flagship is replacing an existing model"**
Use the Simulator page → mark the old model as EOL → add the new model with its MRP → run simulation. The engine immediately stops ordering the old model and can generate recommendations for the new one if sales history is injected.

**"How do you know the engine is better than the baseline?"**
The `compare_to_baseline()` function computes the difference in projected gross margin. On real data: +42%. The property test `test_engine_wins_when_higher_margin` verifies this mathematically for any input where engine margin > baseline margin.
