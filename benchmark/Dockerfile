# Build from the repository root: docker build -f benchmark/Dockerfile .
FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group benchmark --no-install-project

COPY benchmark/load.py benchmark/locustfile.py ./

ENV PATH=/app/.venv/bin:$PATH

# no CMD: the task definition gives the locust command (workload, users, time),
# `aws ecs run-task --overrides` changes it for each run
