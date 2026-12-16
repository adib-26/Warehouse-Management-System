# Contributing

## Local setup

Use Python 3.11 and Node 24. Copy `.env.example` to `.env` for Docker, or export `APP_ENV`, `SECRET_KEY`, `INITIAL_ADMIN_PASSWORD`, `DATABASE_URL`, and `DATABASE_PASSWORD` before starting Uvicorn without Docker. `APP_ENV=test` is only for pytest and only against a database whose name ends in `_test`.

## Tests

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
ruff check config.py stock.py idempotency.py etag.py request_context.py totp.py metrics.py forecast_jobs.py attachment_lists.py routes/orders.py demand_calendar.py forecast_evaluation.py lightgbm_forecasting.py m5_protocol.py ../scripts/benchmark_m5.py
mypy --ignore-missing-imports --follow-imports=silent config.py stock.py etag.py totp.py request_context.py
```

```bash
cd frontend
npm ci
npm run lint
npm test
npm run build
```

API tests need MySQL. They skip when it is unreachable and fail when `REQUIRE_DB=1`.

## Migrations

Add the next function to `SCHEMA_MIGRATIONS` in `backend/database.py` and raise `SCHEMA_VERSION`. Do not edit a migration that has already been applied. MySQL commits each DDL statement immediately, so a migration must notice work it already did and continue. New SQL can keep using `?` placeholders; `database._adapt` turns them into `%s`.

## Stock

`products.quantity` is the company total. `stock_balances` is the quantity in each warehouse. Change them in the same transaction as the movement row. Do not delete a movement to undo it; insert a `REVERSAL` row.
