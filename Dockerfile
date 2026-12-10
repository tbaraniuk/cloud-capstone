FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

WORKDIR /app

# dependencies first: this layer is reused while the lock file is unchanged
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY src src
COPY log_config.json .
RUN uv sync --locked --no-dev --no-editable

ENV PATH=/app/.venv/bin:$PATH

# no CMD: the same image runs both services, the start command picks one:
# uvicorn capstone.coordinator:app (or capstone.shard:app) --host 0.0.0.0 --port 8080
