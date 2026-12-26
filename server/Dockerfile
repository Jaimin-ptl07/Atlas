# syntax=docker/dockerfile:1

FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app


# ---------------------------------------------------------
# Builder
# ---------------------------------------------------------

FROM base AS builder

COPY --from=ghcr.io/astral-sh/uv:0.8.17 /uv /uvx /bin/

COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-install-project


# ---------------------------------------------------------
# Development
# ---------------------------------------------------------

FROM base AS development

COPY --from=builder /app/.venv /app/.venv
COPY --from=ghcr.io/astral-sh/uv:0.8.17 /uv /uvx /bin/

COPY pyproject.toml uv.lock ./

RUN uv sync --locked

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY tests ./tests

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]


# ---------------------------------------------------------
# Production
# ---------------------------------------------------------

FROM base AS production

COPY --from=builder /app/.venv /app/.venv
# Migrations are a separate step: alembic upgrade head
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

ENV PATH="/app/.venv/bin:$PATH" \
    ATLAS_LOG_FORMAT=json

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin atlas
USER 10001

EXPOSE 8000

# One process per container: /metrics and the rate limit count within a process.
# On SIGTERM it finishes the requests it has, for up to 20 seconds.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-access-log", "--no-server-header", "--timeout-graceful-shutdown", "20"]
