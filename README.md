# EduLedger backend

FastAPI + SQLAlchemy 2 + Alembic on Python 3.12, managed with uv. The product specs live in the parent folder's `docs/`.

## Run locally

Start Docker Desktop first.

```bash
uv sync
cp .env.example .env              # local Docker values, no secrets
docker compose up -d --wait       # Postgres 16 on 127.0.0.1:5433
uv run alembic upgrade head       # create the tables
uv run fastapi dev app/main.py    # http://localhost:8000/docs
curl http://localhost:8000/api/v1/health
```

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
