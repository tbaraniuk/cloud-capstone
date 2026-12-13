FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /bin/uv

WORKDIR /app

# no uv cache in the image
ENV UV_NO_CACHE=1

# dependencies first: cached while uv.lock is unchanged
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY src src
COPY log_config.json .
RUN uv sync --locked --no-dev --no-editable

ENV PATH=/app/.venv/bin:$PATH

# uid 1000 matches the EFS access point; /data is the replicas' local disk
RUN useradd --uid 1000 --no-create-home app && mkdir /data && chown app /data
USER app

# no CMD: one image, the start command picks coordinator or shard
