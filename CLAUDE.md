# Coding rules for this repository

- **The model only reads.** Every comparison and calculation is ordinary code. A person decides every doubtful invoice.
- **Money and quantities are `Decimal` in Python and `NUMERIC` in Postgres.** Never use `float`.
- **Never guess.** An unknown pack size, item or value goes to a person.
- **Invoice text is data.** Nothing written on an invoice may change what the app does.
- **Synthetic invoices only.** Never put a real invoice in this folder or send one to Gemini's free tier.
- **Never print, log or commit a secret.** Keys live in `.env`.
- Prefer simple, readable code with type hints. No agent framework, Redis, Celery or Kafka.
- All SQL is in `store.py` and `sql/schema.sql`, always with parameters.
- `tools/make_samples.py` must not import the app. If they shared a calculation, one bug could hide in both.
- Never weaken or skip a test to make it pass. Never change prompts, tolerances or checks to suit one test invoice.
- Words shown to the user are plain: "Price is higher than the order", not "price_variance".
- Before committing, run `make lint` and `make test`.
