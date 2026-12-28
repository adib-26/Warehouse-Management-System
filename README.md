# NovaLedger

NovaLedger is a warehouse management system for catalog, stock, shipments, suppliers, customers, and warehouses. A React application talks to a versioned FastAPI service, and MySQL Community Edition stores the data. The same `/v1` API drives the interface and can be called on its own. Demand forecasts use a rolling average, ARIMA, or one global LightGBM model, and they stay on an isolated M5 test catalog so benchmark sales never change operational stock. On the untouched M5 final split, LightGBM has 4.1% less absolute error than the best of five baselines (95% CI 2.9% to 5.4%) and the lower error on 615 of 1,000 series; see [Results](#results-lightgbm-against-the-baselines).

## Application preview

![NovaLedger dashboard showing stock totals, low-stock items, and recent warehouse activity](docs/application-preview.png)

The dashboard is the signed-in home page: product and stock totals, items at or below their minimum, and recent movements. The sidebar shows only the modules the signed-in role can use.

## Run it

Clone the repository and start the stack with Docker.

```bash
git clone https://github.com/adib-26/Warehouse-Management-System.git
cd Warehouse-Management-System
cp .env.example .env
```

Edit `.env` before the first start:

- Set `SECRET_KEY` to the output of `openssl rand -hex 32`.
- Set `INITIAL_ADMIN_PASSWORD` to a unique password of at least 16 characters and at most 72 UTF-8 bytes.
- Set `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, and `DATABASE_PASSWORD` to the same application password. `DATABASE_PASSWORD` is passed to the driver directly, so characters such as `@` or `#` do not need URL encoding.

```bash
docker compose up --build
```

| Service | Address |
| --- | --- |
| Website | http://localhost:5173 |
| API index | http://localhost:8000/v1 |
| Health | http://localhost:8000/health |
| Interactive API docs | http://localhost:8000/docs |

The first start creates the administrator named by `INITIAL_ADMIN_USERNAME` (default `admin`) with the password from `.env`. Production startup rejects `admin123`, blank secrets, and placeholder values such as `change-me`. An existing database keeps its current users; change a password from Administration → Users. Changing `SECRET_KEY` signs everyone out.

Both published ports bind to `127.0.0.1`. Set `BACKEND_PORT` or `FRONTEND_PORT` in `.env` if 8000 or 5173 is already taken. The containers still listen on 8000 and 80. Nginx proxies `/v1` and `/api` to the API, so the website and API share one browser origin. Set `VITE_API_URL` only when the browser must call an API on another host, and rebuild the frontend after changing it.

MySQL data lives in the `mysql-data` volume and uploads live in `warehouse-data`. Both survive `docker compose down`. Add `-v` only when you mean to delete that data.

Stop the stack with `docker compose down`.

### Without Docker

Start MySQL yourself, then export the same security settings Compose would set. An unset `APP_ENV` is production: the API refuses to start without a unique `SECRET_KEY` of at least 32 characters, and it refuses `admin123` everywhere except `APP_ENV=test`. In `APP_ENV=development`, a missing `SECRET_KEY` is replaced with a random secret for that process only.

```bash
export APP_ENV=development
export SECRET_KEY="$(openssl rand -hex 32)"
export INITIAL_ADMIN_USERNAME=admin
export INITIAL_ADMIN_PASSWORD="$(openssl rand -base64 24)"
export DATABASE_URL=mysql://novaledger@127.0.0.1:3306/novaledger
export DATABASE_PASSWORD=your-mysql-password
export CORS_ORIGINS=http://localhost:5173
```

Point `DATABASE_URL` and `DATABASE_PASSWORD` at MySQL, then run the two processes.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

```bash
cd frontend
npm ci
npm run dev
```

The Vite dev server proxies the API, so the backend must already be on port 8000. Open http://localhost:5173.

## What you can do

- Sign in with a JWT. Passwords are hashed with bcrypt. A new password or a reset must be at least 12 characters and at most 72 UTF-8 bytes.
- Give Admin, Manager, and Operator their own read, write, and delete rights per module.
- Keep a product catalog with search, tags, categories, low-stock levels, CSV export, and CSV or Excel import.
- Record inbound and outbound shipments, attach documents, and import shipment files.
- Adjust stock and review a filterable movement history.
- Track lots with FIFO and FEFO allocation, expiry, and a reconciliation report.
- Manage suppliers, customers, and real warehouses.
- Read an audit log of sign-ins, account changes, and inventory actions.
- Forecast demand with a rolling average, ARIMA, or LightGBM, compare them on the same holdout, and project stockout risk.
- Read the Demand Dashboard: LightGBM's holdout scorecard against five baselines, and recent demand with the latest forecast.

## Roles

| Role | What it can do |
| --- | --- |
| Admin | Every module, including users, permissions, and warehouses |
| Manager | Read and write operational modules, without delete |
| Operator | Day-to-day inventory work, and read-only access where the matrix says so |

The matrix is editable. A person who can write Administration can manage only accounts and roles that have no more access than their own. Only an administrator can change the admin role, their own role's permissions, or grant a right they do not have. Deleting a product, supplier, customer, or attachment needs that module's delete right. The audit report is visible to anyone who can read Administration.

## Stack

| Part | Choice |
| --- | --- |
| Interface | React 19, Vite, React Router 7, Motion |
| API | FastAPI, Uvicorn, REST under `/v1` |
| Auth | JWT (PyJWT) and bcrypt |
| Database | MySQL Community Edition 8.4 |
| Forecasts | Rolling average, seasonal naive, statsmodels ARIMA(1,1,1), and LightGBM 4.7 |
| Files | python-multipart and openpyxl |
| Web server | Nginx in front of the built interface |
| Containers | Docker Compose |
| Checks | pytest, ESLint, GitHub Actions |

```text
Browser
  │  JWT
  ▼
React
  │  /v1 and /api
  ▼
FastAPI
  │
  ▼
MySQL
```

## Layout

```text
.
├── docker-compose.yml
├── docs/application-preview.png
├── docs/benchmarks/             # M5 benchmark report (Markdown and JSON)
├── datasets/m5/sample/          # 1,000-series multi-store sample
├── scripts/                     # M5 bootstrap, loader, benchmark, and test runner
├── backend/
│   ├── main.py
│   ├── database.py              # schema and migrations
│   ├── lightgbm_forecasting.py  # global LightGBM forecaster
│   ├── forecast_evaluation.py   # holdout metrics, bootstrap, segments
│   └── routes/                  # auth, catalog, shipments, batches, forecasts
└── frontend/src/pages/          # one screen per module
```

## API

Interactive docs stay current at http://localhost:8000/docs. Every route below needs `Authorization: Bearer <token>` except login. Lists return `{ "data", "meta" }` with `limit` and `offset`. Creates return 201 and a `Location` header. Deletes return 204.

| Area | Endpoints |
| --- | --- |
| Auth | `POST /v1/auth/login`, `GET /v1/auth/me` |
| Products | `GET/POST /v1/products`, `GET/PATCH/DELETE /v1/products/{id}`, `GET /v1/products/export`, `GET /v1/products/facets`, `POST /v1/products/imports` |
| Movements | `GET/POST /v1/movements`, `DELETE /v1/movements/{id}` |
| Stats | `GET /v1/stats?activity_days=7` |
| Suppliers and customers | list, read, create, patch, delete under `/v1/suppliers` and `/v1/customers` |
| Shipments | `/v1/inbound-shipments` and `/v1/outbound-shipments`, plus nested `/attachments` and `/imports` |
| Attachments | `GET/DELETE /v1/attachments/{id}` |
| Warehouses | `GET/POST /v1/warehouses`, `PATCH /v1/warehouses/{id}` |
| Users | `GET/POST /v1/admin/users`, `PATCH /v1/admin/users/{id}` |
| Permissions | `GET/PUT /v1/admin/permissions` |
| Audit | `GET /v1/audit-logs` and `GET /v1/admin/audit-logs` |
| Lots | `/api/batches`, `/api/products/{id}/batches`, `/api/outbound/{id}/allocate` |
| Forecasts | `/v1/forecasts`. `runs`, `overview`, `products`, `run`, `alerts`, and `stockout-predictions` are also mounted under `/api/forecast` until 1 July 2026. `rolling-average`, `arima`, `lightgbm`, `compare`, `m5-evaluations`, `benchmarks`, `demand-summary`, `demand-history`, and run results exist only under `/v1/forecasts`. |

Product, inbound, and outbound imports accept case-insensitive headers, skip blank rows, and require UTF-8 CSV. A row that matches more than one product, supplier, or customer is rejected. If MySQL rolls the import back, the API returns 409 and nothing from that file is saved.

Shipment dates are calendar dates. The API rejects a date that has not started anywhere yet (later than today in UTC+14). An omitted date uses the UTC date.

### Lots

`POST /api/batches` receives a real lot. For a product that already has stock, the first receipt uses `opening_balance: true` and both quantities must equal the current on-hand balance. After tracking is on, product edits, manual movements, and ordinary inbound receipts cannot change that quantity; later receipts go through batches.

`POST /api/outbound/{id}/allocate` takes `AUTO`, `FIFO`, or `FEFO`. `AUTO` uses FEFO when eligible lots have expiry dates, and FIFO otherwise. The transaction locks the product and the lots, then commits the balances, allocations, and stock movement together. Expired, blocked, and empty lots are skipped. If the lots cannot cover the order, nothing is allocated.

`GET /api/batches/reconciliation` lists products whose lot total differs from on-hand. `POST /api/products/{id}/batches/reconcile` sets on-hand to that total and records the adjustment.

M5 sales are not turned into lots. A development script can add marked synthetic lots on test products only:

```bash
python3 scripts/seed_m5_sample_batches.py --count 10
python3 scripts/seed_m5_sample_batches.py --count 10 --apply
```

## Forecasting

Forecasts read demand history. They do not change product quantities, shipments, or stock movements.

| Model | Route | What it does |
| --- | --- | --- |
| Rolling average | `POST /v1/forecasts/rolling-average` | Mean of the last 7, 14, or 30 calendar days, repeated across the horizon |
| ARIMA | `POST /v1/forecasts/arima` | ARIMA(1,1,1) on up to 100 series, with a rolling-average fallback |
| LightGBM | `POST /v1/forecasts/lightgbm` | One gradient-boosted model across every sampled series, predicting each horizon day directly |
| Compare | `POST /v1/forecasts/compare` | Scores the three windows, seasonal naive, ARIMA, and LightGBM on one holdout |
| M5 backtest | `POST /v1/forecasts/m5-evaluations` | The same six models on the fixed 28-day development or final split, up to 1,000 series |
| Stockout | `POST /v1/forecasts/runs/{id}/stockout-predictions` | Remaining stock, first stockout date, and risk band |

`POST /v1/forecasts/run` and `POST /api/forecast/run` accept one body for any source and model (`rolling_average`, `arima`, or `lightgbm`):

```json
{ "source": "WMS", "model": "rolling_average", "horizon_days": 28 }
```

`source` is `WMS` for operational products or `M5` for the test catalog. Missing WMS days count as zero. M5 zero-sales days stay in the series. A run samples at most 1,000 series. ARIMA needs 90 calendar days and 10 nonzero days; otherwise that series uses the rolling average and the saved row says so. LightGBM needs 56 days of history and 1,000 training rows across the sample; otherwise every series gets the rolling average and the run records why. Negative predictions are stored as zero.

Generating a run needs reports write access. Reading runs, results, the Forecasts screen, and the Demand Dashboard needs reports read access.

Other forecast reads:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/v1/forecasts/runs` | Run history |
| GET | `/v1/forecasts/runs/{id}/results` | Daily predictions |
| GET | `/v1/forecasts/runs/{id}/evaluation` | MAE, RMSE, WAPE, bias, MASE, and RMSSE per series for a backtest |
| GET | `/v1/forecasts/benchmarks` | M5 evaluations and holdout comparisons with their headline result |
| GET | `/v1/forecasts/runs/{id}/benchmark` | Scorecard, bootstrap intervals, win rates, error by horizon, demand-pattern segments, and feature importance |
| GET | `/v1/forecasts/demand-summary` | Recent demand, weekday profile, top products, and the latest forward forecast |
| GET | `/v1/forecasts/demand-history` | Zero-filled daily demand for all series, one product, or one series |
| GET | `/v1/forecasts/overview` | Run counts and coverage |
| GET | `/v1/forecasts/products` | Product totals for the latest forward run, or a `run_id` |
| GET | `/v1/forecasts/products/{id}` | One product's daily rows |
| GET | `/v1/forecasts/alerts` | Live low stock, plus critical, high, and warning forecast risk |
| PUT | `/api/products/{id}/reorder-settings` | Lead time, safety stock, and review period for one product and warehouse |

A stockout projection sums the run's daily demand and compares it with product-level stock, because on-hand quantity is not stored per warehouse. Batch-tracked products use the sum of unexpired available lots. Risk defaults to critical through 3 days, high through 7, warning through 14, and healthy after that. An M5 projection has no real on-hand balance, so it requires `simulated_starting_stock` and is labeled as a scenario. Receipts in that request affect only the projection.

The two fixed M5 backtests are not editable. Development trains on `d_1`–`d_1885` and tests `d_1886`–`d_1913` (2016-03-28 through 2016-04-24). Final trains on `d_1`–`d_1913` and tests `d_1914`–`d_1941` (2016-04-25 through 2016-05-22).

### LightGBM model

- **One global model.** Every sampled series trains the same model, so a slow-moving item borrows weekday, holiday, and level patterns from similar items and stores.
- **Direct multi-horizon.** Each training row pairs what was known at a forecast origin with demand `h` days later, and `h` is a feature. Predictions never feed back in, so error does not compound over the 28 days.
- **No leakage.** Demand features for a row use only days up to its origin. Calendar features (weekday, holidays, SNAP days for the M5 states) describe the target date, which is known in advance.
- **Features.** Trailing means from 7 to 364 days, volatility, share of zero days, days since the last sale, same-weekday means, last year's level and seasonal shape, and the same trend, weekday, and seasonal signals computed on store, item, and department-in-store totals, which are far less noisy than one item in one store.
- **Training.** Origins every 28 days back from the cutoff (up to 2 million rows), Tweedie loss for zero-heavy unit demand, 1,500 trees at learning rate 0.05, fixed seeds and deterministic mode. Days before an item's first sale are treated as "not yet listed", not as zero demand.
- **Settings were chosen before the final split was scored**, on three backtests with cutoffs `d_1829`, `d_1857`, and `d_1885`. An earlier version that early-stopped on pooled RMSE kept only 50 to 212 trees and scored 0.5 to 3.2 WAPE points worse on those folds, so the model trains a fixed number of rounds; smaller training sets get proportionally fewer.

### Results: LightGBM against the baselines

`python scripts/benchmark_m5.py` reruns both fixed splits on the committed 1,000-series sample with the same model and scoring code as the API. It needs no database and takes about 2.5 minutes on 8 cores. ARIMA is fitted to every eligible series here; the API caps fits at 250. The full report, with every baseline comparison and the development split, is in [docs/benchmarks/m5_benchmark.md](docs/benchmarks/m5_benchmark.md).

Final split, scored once after the settings were fixed (`d_1914`–`d_1941`, 1,000 series, 28,000 daily observations):

| Model | WAPE ↓ | RMSSE ↓ | MASE ↓ | MAE ↓ | Bias |
| --- | ---: | ---: | ---: | ---: | ---: |
| **LightGBM** | **74.47%** | **0.734** | **1.579** | **1.081** | −0.018 |
| ARIMA(1,1,1) + 7-day fallback | 77.69% | 0.747 | 1.612 | 1.128 | +0.071 |
| 7-day rolling average | 77.74% | 0.777 | 1.645 | 1.129 | −0.024 |
| 14-day rolling average | 78.34% | 0.761 | 1.629 | 1.138 | +0.027 |
| 30-day rolling average | 78.91% | 0.751 | 1.628 | 1.146 | +0.092 |
| Seasonal naive (weekly) | 90.09% | 0.981 | 1.853 | 1.308 | −0.024 |

- Against the best baseline (ARIMA by WAPE), LightGBM removes 4.1% of the absolute error (95% CI 2.9% to 5.4%) and 1.8% of RMSSE (95% CI 1.3% to 2.3%). It has the lower MAE on 615 of 1,000 series; ARIMA is closer on 373, and 12 tie.
- Against the M5 competition's seasonal naive benchmark, WAPE falls 17.3% and RMSSE 25.2%.
- The gain holds in every demand pattern. WAPE drops from 51.0% to 48.7% on smooth series, 65.7% to 60.8% on erratic, 103.7% to 99.8% on intermittent, and 83.6% to 81.5% on lumpy.
- On the development split, which was one of the tuning folds and is therefore optimistic, the gain over the best baseline is 6.0% (95% CI 4.4% to 7.8%).

Intervals are 95% paired bootstraps over series (2,000 resamples). WAPE is total absolute error over total demand. RMSSE is the M5 metric: each series' RMSE scaled by its own day-to-day variation from its first sale, then averaged; it is unweighted because the sample has no prices for M5's dollar weights. Item-level daily demand in M5 is mostly zeros, so WAPE above 70% is normal at this level.

### Demand Dashboard

Reports → Demand Dashboard (`/demand`) reads saved runs; it never recomputes a score. The top section shows the selected M5 evaluation or holdout comparison: headline error reduction with its interval, a leaderboard of all six models, error by days ahead, pooled actual against forecast demand, feature importance, WAPE by demand pattern, and the series where LightGBM gained or lost the most, each with a chart of its history and the competing forecasts. Someone with reports write access can start a new benchmark there; with `FORECAST_ASYNC=1` the page polls the job until it finishes.

The lower section shows recent demand for operational or M5 data: totals against the previous period, daily demand with a 7-day average and the latest forward forecast, the weekday profile, and the top products with weekly trends. A new install with no outbound demand opens on the M5 sample.

### Rebuild the multi-store sample

A clone includes the sample that was actually used, not the unused full sales and price files:

- `datasets/m5/sample/m5_sample_1000_series.csv` — 100 items in all 10 stores, 1,000 series
- `datasets/m5/sample/m5_sample_1000_daily_sales.csv.gz` — 1,941,000 daily rows from 2011-01-29 through 2016-05-22, including zero-sales days
- `datasets/m5/sample/m5_sample_1000_daily_sales.metadata.json` — counts and checksum

The mapping file is not in Git. It contains database IDs that only exist after bootstrap. From the repository root, with MySQL running and `.env` filled in:

```bash
python3 scripts/bootstrap_m5_test_catalog.py \
  --sales datasets/m5/sample/m5_sample_1000_series.csv \
  --output datasets/m5/processed/m5_mapping.csv \
  --force
python3 scripts/load_m5_forecast.py \
  --input datasets/m5/sample/m5_sample_1000_daily_sales.csv.gz \
  --mapping datasets/m5/processed/m5_mapping.csv \
  --replace
```

Bootstrap creates only `is_forecast_test=1` products and warehouses. The loader writes mappings, an import audit row, and `M5` demand history. A new database has no operational products until you add them in the app. Host-side scripts read `.env` and expect `DATABASE_URL` on `127.0.0.1`; the API container uses the Compose hostname `mysql`.

The full Kaggle files are optional and gitignored. Place them under `datasets/m5/raw/m5-forecasting-accuracy/`, then `python3 scripts/prepare_m5.py` writes the long daily file and `python3 scripts/validate_m5.py` checks it. Importing all 30,490 series is a separate, much larger load. Try the 1,000-series sample first.

## Upgrades and backups

Startup applies numbered migrations and records them in `schema_migrations`. The current schema version is 13; version 13 adds RMSSE and the demand pattern to each benchmark row. Add a new migration in `backend/database.py`; do not edit one that existing databases have already applied. MySQL commits DDL on its own, so each migration must be safe to run again. Keep the `mysql-data` volume when you pull a new image.

Stock is one company total on `products.quantity` plus a balance per warehouse in `stock_balances`. A receipt or adjustment that names a warehouse changes both. Outbound for a product that is not batch-tracked can only leave the warehouse that holds the units. Forecast jobs stay on the request unless `FORECAST_ASYNC=1`, which Compose sets; the API then returns 202, the run is finished by a worker thread in the same process, and the interface polls `GET /v1/forecasts/jobs/{id}`. One LightGBM fit runs at a time. Compose sets `LIGHTGBM_NUM_THREADS=1` to match the API container's single CPU and allows it 2 GB, because a 1,000-series benchmark peaks near 700 MB while LightGBM bins its features. A 1,000-series M5 benchmark takes a few minutes on that one CPU.

```bash
docker compose exec -T mysql sh -c 'exec mysqldump --single-transaction --no-tablespaces -unovaledger -p"$MYSQL_PASSWORD" novaledger' > novaledger-database.sql
docker run --rm -v warehouse-management-system_warehouse-data:/data:ro -v "$PWD":/backup alpine \
  tar -C /data -czf /backup/novaledger-uploads.tgz .
```

Keep both files. To restore, load the SQL into an empty database and extract the archive onto a new `warehouse-data` volume, then start Compose with the same `SECRET_KEY`. Rehearse that restore before you need it. `scripts/backup.sh` writes both pieces. Nothing deletes `audit_logs` newer than a year or forecast runs inside the newest 20.

```bash
docker compose exec -T mysql sh -c 'exec mysqldump --single-transaction --no-tablespaces -unovaledger -p"$MYSQL_PASSWORD" novaledger' > novaledger-pre-upgrade.sql
```

Point every API process at the same `DATABASE_URL` and `DATABASE_PASSWORD`. Do not share one MySQL data volume across hosts. `APP_ENV=test` empties tables on startup, and the API refuses that mode unless the database name ends in `_test`.

## Checks

GitHub Actions runs the API tests against MySQL 8.4, the M5 script tests, the frontend lint and build, and a container smoke test.

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
(cd .. && python -m pytest -q scripts/tests)
```

```bash
cd frontend
npm ci
npm run lint
npm run build
```

`PYTHON=./.venv/bin/python ./scripts/test_api_integration.sh` runs the API suite against a disposable MySQL on `127.0.0.1:3307` and removes only that test volume.

`python scripts/benchmark_m5.py --output docs/benchmarks` regenerates the benchmark report. It is not part of CI because it trains on the full sample. On macOS, LightGBM needs the OpenMP runtime first: `brew install libomp`.

## Production notes

Keep the Compose ports on loopback and put TLS in front of the website. Do not publish the API port on its own. Turn on HSTS only at that HTTPS boundary.

Nginx allows a burst of 20 login attempts per client address, then one every 3 seconds. Further attempts get HTTP 429, and failed sign-ins are stored as `LOGIN_FAILED`. If another proxy sits in front, set `set_real_ip_from` and `real_ip_header` in `frontend/nginx.conf` so the limit is not shared by everyone behind that proxy.

`MAX_UPLOAD_BYTES` (default 10 MiB) is enforced by both Nginx and the API.

## Author

Mahbub
