# Every command in one place. Needs uv, make, and Docker or Podman.
.PHONY: setup lint test samples stop

COMPOSE = uv run python tools/compose.py

setup:
	uv sync --locked

lint:
	uv run ruff check .
	uv run ruff format --check .

test:
	$(COMPOSE) up -d db
	uv run pytest

stop:
	$(COMPOSE) stop

samples:
	uv run python tools/make_samples.py
