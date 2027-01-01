# Kinz Margin Guardian Pipeline

> An automated data engineering pipeline that tracks KINZ product COGS, ingests simulated daily competitor pricing, calculates real-time B2B and B2C profit margins, and triggers Slack alerts when margins drop below critical thresholds.

---

## Table of Contents

1. [Architecture](#architecture)
2. [Tech Stack](#tech-stack)
3. [Repository Structure](#repository-structure)
4. [Quick Start](#quick-start)
5. [Airflow DAG](#airflow-dag)
6. [FastAPI Backend](#fastapi-backend)
7. [Streamlit Dashboard](#streamlit-dashboard)
8. [What-If Simulator](#what-if-simulator)
9. [Security](#security)
10. [CI/CD](#cicd)

---

## Architecture

```mermaid
flowchart TD
    subgraph Orchestration["Apache Airflow"]
        DAG[margin_guardian_dag.py]
        T1[ingest_competitor_prices]
        T2[validate_ingested_data]
        T3[calculate_margins]
        T4[check_thresholds]
        T5[send_slack_alert]
        T6[cleanup_old_prices]
    end

    subgraph Data["PostgreSQL"]
        DB[(margin_guardian DB)]
        P[products]
        DP[daily_prices]
        MH[margin_history]
        AL[alerts]
    end

    subgraph API["FastAPI Backend"]
        AUTH[JWT Auth]
        CRUD[COGS CRUD]
        THR[Threshold Config]
    end

    subgraph UI["Streamlit Dashboard"]
        GAUGE[Margin Health Gauge]
        TREND[Margin Erosion Timeline]
        WHATIF[What-If Simulator]
    end

    subgraph Alert["Alerting"]
        SLACK[Slack Webhook]
    end

    T1 --> DP
    DP --> T2
    T2 -->|valid| T3
    T2 -->|invalid| T6
    T3 --> MH
    MH --> T4
    T4 --> AL
    AL --> T5
    T5 --> SLACK
    T4 --> T6

    API --> DB
    UI --> DB
    P --> T3
```

---

## Tech Stack

| Layer          | Technology                                    |
|----------------|-----------------------------------------------|
| Orchestration  | Apache Airflow 2.9 (containerized)            |
| Database       | PostgreSQL 16                                 |
| Backend API    | FastAPI + SQLAlchemy + JWT (PyJWT)            |
| Dashboard      | Streamlit + Plotly                            |
| DevOps         | Docker Compose, GitHub Actions                |
| Testing        | pytest                                        |

---

## Repository Structure

```
kinz-margin-guardian-pipeline/
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
├── LICENSE
├── .env.example
├── .gitignore
├── .pre-commit-config.yaml      # ruff hooks
├── docker-compose.yml
├── Makefile
├── requirements.txt            # shared deps + pytest/ruff (used by make setup)
├── requirements-api.txt
├── requirements-dashboard.txt
├── requirements-airflow.txt
│
├── .github/
│   ├── ISSUE_TEMPLATE/bug_report.md
│   ├── dependabot.yml
│   └── workflows/ci.yml
│
├── airflow/
│   ├── Dockerfile
│   ├── dags/
│   │   └── margin_guardian_dag.py
│   └── plugins/                 # empty (.gitkeep), mounted into the Airflow containers
│
├── api/
│   ├── __init__.py
│   ├── main.py
│   ├── auth.py
│   ├── models.py
│   ├── database.py
│   ├── Dockerfile
│   └── routes/
│       ├── __init__.py
│       ├── products.py
│       ├── thresholds.py
│       └── alerts.py
│
├── dashboard/
│   ├── app.py
│   ├── analysis.py              # pure data helpers behind app.py (tested)
│   └── Dockerfile
│
├── analytics/
│   └── margin_risk_analysis.ipynb
│
├── docs/
│   └── IMPROVEMENTS.md
│
├── scripts/
│   ├── demo.py
│   ├── init_db.sql
│   ├── price_floor.py
│   ├── seed_products.py
│   ├── simulate_competitor_prices.py
│   └── stress_grid.py
│
├── src/
│   ├── __init__.py
│   ├── margin_engine.py
│   ├── price_floor.py
│   ├── stress.py
│   ├── alert_manager.py
│   ├── dag_logic.py
│   └── config.py
│
├── tests/
│   ├── conftest.py
│   ├── test_alert_manager.py
│   ├── test_api.py
│   ├── test_api_without_astk.py
│   ├── test_auth_defaults.py
│   ├── test_cors.py
│   ├── test_dag_logic.py
│   ├── test_dashboard_analysis.py
│   ├── test_demo.py
│   ├── test_dependabot_config.py
│   ├── test_env_example.py
│   ├── test_margin_engine.py
│   ├── test_price_floor.py
│   ├── test_readme_claims.py
│   └── test_stress.py
│
└── .streamlit/config.toml
```

---

## Quick Start

### Prerequisites

- Docker 24+ and Docker Compose v2
- 4GB+ RAM (Airflow + Postgres + API + Streamlit)

### One-command spin-up

```bash
git clone https://github.com/Kinz-org/kinz-margin-guardian-pipeline.git
cd kinz-margin-guardian-pipeline
cp .env.example .env
# Edit .env with your Slack webhook URL, JWT_SECRET and API_PASSWORD.
# The API refuses to authenticate (503) while either is still the repo default;
# ALLOW_INSECURE_DEFAULTS=1 lifts that for local development only.
docker compose up --build -d
```

### Access the services

| Service          | URL                          | Default Login         |
|------------------|------------------------------|-----------------------|
| Airflow UI       | http://localhost:8080        | admin / admin         |
| FastAPI Docs     | http://localhost:8000/docs   | JWT required          |
| Streamlit        | http://localhost:8501        | No auth (internal)    |
| PostgreSQL       | localhost:5432 (internal)    | kinz_guardian / .env  |

### Initialize the database

Postgres creates the schema itself on first start: `docker-compose.yml` mounts
`scripts/init_db.sql` as `/docker-entrypoint-initdb.d/01_init_db.sql`, which runs
once on an empty volume. Then seed the products:

```bash
docker compose exec api python scripts/seed_products.py
```

### Try it without Docker

`scripts/demo.py` runs the margin and alert logic on five synthetic products. It
needs no Docker, Postgres, Airflow or secrets:

```bash
python3 -m venv .venv && .venv/bin/pip install pandas numpy pydantic SQLAlchemy
.venv/bin/pip install -e .
.venv/bin/python scripts/demo.py
```

`scripts/price_floor.py` answers the question before the alert: how low can the
competitor price go before a product alerts? For each product it prints the
lowest competitor price, to the millime, at which neither the B2C nor the B2B
margin is below the threshold, and how far today's price sits above or below it.
The floor is checked against the same engine that raises the alerts, including
its rounding of margins to two decimals, so the two can't disagree.

```bash
.venv/bin/python scripts/price_floor.py                # the demo catalogue
.venv/bin/python scripts/price_floor.py --cogs 30      # one product: 58.819 TND
.venv/bin/python scripts/price_floor.py --cogs 30 --price 62 --threshold 35
```

`scripts/stress_grid.py` looks at the other side of the squeeze, supplier costs,
and at both sides together. For each product it prints the COGS ceiling: the
highest cost, to the millime, that still clears the threshold at today's
competitor price, and how much the current cost can still rise. Then it prints a
grid of how many products would alert for each competitor-price drop (rows) and
COGS rise (columns). Every cell is counted by the real engine, so the 0% / 0%
cell is exactly the number of products `demo.py` flags for the same seed.

```bash
.venv/bin/python scripts/stress_grid.py                # seed 42, default steps
.venv/bin/python scripts/stress_grid.py --price-drops 0,10,20 --cogs-rises 0,15,30
.venv/bin/python scripts/stress_grid.py --threshold 35 --json /tmp/stress.json
```

---

## Airflow DAG

**File:** `airflow/dags/margin_guardian_dag.py`
**Schedule:** `0 6 * * *` (daily at 06:00 UTC = 07:00 Africa/Tunis)

### Tasks

| Task | Operator | Purpose |
|------|----------|---------|
| `ingest_competitor_prices` | PythonOperator | Simulates fetching daily competitor prices (±5% noise) |
| `validate_ingested_data` | ShortCircuitOperator | Validates `competitor_price > 0` and `cogs > 0`; skips downstream if invalid |
| `calculate_margins` | PythonOperator | Computes B2B (price × 0.85) and B2C margins per product |
| `check_thresholds` | PythonOperator | Checks if margin < threshold (default 40%) per product |
| `send_slack_alert` | PythonOperator | Sends formatted Slack message if any alerts triggered |
| `cleanup_old_prices` | PythonOperator | Deletes daily_prices older than 90 days |

### Margin Formula

```
B2C Price  = Competitor price
B2B Price  = Competitor price × 0.85 (15% B2B discount)

B2C Margin % = (B2C Price - COGS) / B2C Price × 100
B2B Margin % = (B2B Price - COGS) / B2B Price × 100

If margin < threshold → trigger alert
```

---

## FastAPI Backend

**File:** `api/main.py`
**Port:** 8000
**Docs:** http://localhost:8000/docs

### Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/auth/token` | - | Login → get JWT token |
| GET | `/products` | JWT | List all products + COGS |
| POST | `/products` | JWT | Create a new product |
| PUT | `/products/{id}` | JWT | Update product COGS or price |
| DELETE | `/products/{id}` | JWT | Deactivate a product |
| GET | `/thresholds` | JWT | List alert thresholds per product |
| PUT | `/thresholds/{product_id}` | JWT | Update threshold for a product |
| GET | `/alerts` | JWT | View alert history |
| GET | `/products/margins/latest` | JWT | Get latest margins for all products |

`PUT /thresholds/{product_id}`, `PUT /products/{id}` and `DELETE /products/{id}` return
`404` for an unknown id. `PUT /products/{id}` leaves omitted fields unchanged; an explicit
`null` clears `category`, `b2b_price_tnd` or `b2c_price_tnd`, and is refused with `422` on the
other fields. Browser origins allowed to call the API are set with the
comma-separated `CORS_ALLOW_ORIGINS` env var (default `http://localhost:8501`; `*` is ignored).

---

## Streamlit Dashboard

**File:** `dashboard/app.py`
**Port:** 8501

### Features

1. **Margin Health Gauge** - Plotly gauge indicator per product (red <30%, amber 30-40%, green >40%)
2. **Margin Erosion Timeline** - Time-series line chart of B2B + B2C margins
3. **Alert Log Table** - Sortable history of all triggered alerts
4. **Product Comparison** - Bar chart comparing current margins across all products
5. **COGS vs Price Scatter** - Scatter plot with margin % as bubble size

---

## What-If Simulator

The dashboard includes a **"🔮 What-If Simulator"** tab that lets business stakeholders:

1. Select a product from a dropdown
2. Adjust COGS via a slider (±20%)
3. Adjust competitor price via a slider (±30%)
4. Instantly see recalculated B2B and B2C margins on Plotly gauges
5. See whether the new scenario would trigger an alert

This provides interactive decision-support for pricing and procurement decisions.

---

## Security

See [SECURITY.md](SECURITY.md) for the full security policy.

Key controls:
- Database credentials in `.env` (gitignored)
- JWT auth on every API endpoint except `/`, `/health` and `/auth/token` (60-min expiry, HS256)
- Slack webhook URL stored as env var, never logged
- Postgres not exposed to host (internal Docker network)
- SQLAlchemy ORM (parameterized queries - no SQL injection)
- Pydantic input validation on all API payloads

---

## CI/CD

GitHub Actions workflow (`.github/workflows/ci.yml`):
- Python 3.11 + 3.12 matrix
- Syntax check all `.py` files
- pytest unit tests
- Docker build smoke test

---

## License

MIT - see [LICENSE](LICENSE).
