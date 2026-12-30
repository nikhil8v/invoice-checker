# Runbook

For the person who looks after the app. Run every command in the project folder.

## Is it working?

```
make logs
```

A healthy worker says `worker started` and then one line for each invoice. The logs never contain invoice values.

To see the queue:

```
uv run python tools/compose.py exec -T db psql -U invoice -c "SELECT invoice_id, status, attempts, run_after, locked_until FROM jobs WHERE status IN ('waiting', 'running')"
```

## An invoice stays on "Being read"

1. **Wait three minutes.** If the worker stopped halfway, its job becomes free after that and is taken again.
2. Look at `make logs`. If the worker isn't running, start everything again with `make run` (or `make demo`).
3. After 5 failed attempts the invoice moves to the review queue with an empty form. No invoice stays stuck for good.

A failed invoice isn't read again. Type its values in from the picture.

## The Gemini limit was reached

The log says `will retry in ... s: The Gemini limit was reached`.

- **For a minute:** nothing to do. The app waits as long as Google asks.
- **For the day:** invoices go to the review queue with empty forms. Type them in, or stop uploading until the limit
  resets.
- **If it happens often:** check your limits in [AI Studio](https://aistudio.google.com/rate-limit). Lower
  `GEMINI_REQUESTS_PER_MINUTE` in `.env` and run `make run`. Limits belong to a Google project, so another app using the
  same project also uses them up.

If the log says `Gemini refused the request (error 400)` or `(error 403)`, the key is probably wrong. Check `.env` and
run `make run`.

## An order file is refused

The page lists each row and reason, and nothing from the file is saved. Common causes:

| Message | Fix |
|---|---|
| The file isn't UTF-8 text | In Excel, save as "CSV UTF-8 (Comma delimited)" |
| missing column | The first row must have the headings used in `sample_data/orders/dev_orders.csv` |
| has a wrong check digit | A character in the GSTIN is mistyped |
| isn't a date | Use 2026-04-05 or 05/04/2026, day first |
| was imported before with different details | Orders can't be edited after import. Use a new order number |

To close an order, import it again with the same details and the status `closed`.

## Back up and restore

The app must be running.

```
make backup
```

This saves the database and the uploaded files in `storage/backups/<date and time>`. The folder holds business data and
isn't encrypted, so keep it somewhere safe.

```
make restore FOLDER=storage/backups/2026-12-31_10-30-00
```

This asks first, then replaces all the data. If the database part fails, the old data stays.

## Start again from nothing

```
make reset
```

This asks first, then deletes every order, invoice, uploaded file and audit record in the app. Backups are kept.

## Change the rounding differences

Edit [config/shop.yaml](../config/shop.yaml) and run `make run`. Invoices already waiting are checked again when someone
corrects or approves them.
