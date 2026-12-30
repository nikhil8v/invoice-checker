# One image for the API, the worker and the web page. docker-compose.yml chooses which one to start.
FROM docker.io/library/python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH"

WORKDIR /app
# Libraries first, so a change to the code doesn't install them again.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY config config
COPY sql sql
COPY src src
COPY web web
COPY sample_data/orders sample_data/orders
COPY sample_data/invoices sample_data/invoices
COPY evals/recordings evals/recordings
# Editable, so the app finds config, sql and recordings beside its source code.
RUN uv sync --locked --no-dev

# Run as an ordinary user, who may only write to the storage folder.
RUN useradd --create-home app && mkdir -p storage/files && chown -R app storage
USER app
