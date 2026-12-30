# Every command in one place. Needs uv, make, and Docker or Podman.
.PHONY: setup demo run check samples record test lint backup restore stop reset logs

COMPOSE = uv run python tools/compose.py

# Install everything
setup:
	uv sync --locked

# Start the app with sample orders and 8 invoices read from recordings. No key needed
demo: export READER = recorded
demo:
	$(COMPOSE) up -d --build
	$(COMPOSE) exec -T api python -m invoice_checker.cli demo

# Start the app with live Gemini reading at http://localhost:8501
run: export READER = live
run:
	uv run python -m invoice_checker.cli need-key
	$(COMPOSE) up -d --build
	@echo Open http://localhost:8501

# Read and check one invoice without saving anything: make check FILE="path/to/invoice.pdf"
check:
	$(COMPOSE) up -d db
	uv run python -m invoice_checker.cli check "$(FILE)"

# Create the synthetic invoices again
samples:
	uv run python tools/make_samples.py

# Read the development invoices with Gemini again and save the responses. Needs a key
record:
	uv run python evals/record.py dev

test:
	$(COMPOSE) up -d db
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

# Show what the worker and the API are doing
logs:
	$(COMPOSE) logs --tail 50 worker api

# Stop the containers and keep the data
stop:
	$(COMPOSE) stop

# Save the database and the uploaded files in storage/backups
backup:
	uv run python tools/backup.py backup

# Replace the app's data with a backup, after asking: make restore FOLDER=storage/backups/...
restore:
	uv run python tools/backup.py restore "$(FOLDER)"

# Delete the app's local data after asking
reset:
	uv run python tools/reset.py
