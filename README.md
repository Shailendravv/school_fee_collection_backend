# EduLedger backend

FastAPI + SQLAlchemy 2 + Alembic on Python 3.12, managed with uv. The product specs live in the parent folder's `docs/`.

## Run locally

Start Docker Desktop first.

```bash
uv sync
cp .env.example .env              # then set JWT_SECRET (the file says how)
docker compose up -d --wait       # Postgres 16 on 127.0.0.1:5433
uv run alembic upgrade head       # create the tables
uv run fastapi dev app/main.py    # http://localhost:8000/docs
curl http://localhost:8000/api/v1/health
```

## First sign-in

There is no self-registration. Create the first admin once; the command prints a temporary password that must be changed at first sign-in.

```bash
uv run python -m app.cli create-admin --email sample.admin@example.test --name "Sample Admin"
```

## Sample data

```bash
uv run python -m app.seed_sample --students 50
```

Adds labelled sample classes, fees, students, invoices and three staff accounts (passwords printed once). It refuses production and databases with non-sample students. Rows can't be removed by the app afterwards.

## Database roles

The API connects as `eduledger_api`, which cannot change or delete ledger and audit rows. A new database volume gets the role from `docker/initdb/`. For a volume created before that script existed, run once:

```bash
docker exec eduledger-pg psql -U postgres -c "CREATE ROLE eduledger_api LOGIN PASSWORD 'eduledger_api' IN ROLE eduledger_app;"
```

A migration that adds a table must also `GRANT` on it to `eduledger_app`.

## Check

```bash
uv run ruff check .
uv run mypy app
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5433/eduledger_test uv run pytest
```

Integration tests are skipped when `TEST_DATABASE_URL` is not set. pytest does not read it from `.env`.

## Windows note

Use `127.0.0.1`, not `localhost`, in database URLs: `localhost` tries IPv6 first and each new connection waits about 15 seconds.

psycopg's async mode needs a selector event loop. `fastapi dev` (with reload) and the tests already use one. `fastapi run` on Windows does not, so use `fastapi dev` locally.
