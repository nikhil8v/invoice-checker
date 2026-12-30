# Invoice checker

Reads a supplier's invoice, compares it with what a small shop ordered, and sends anything doubtful to a person.

[![CI](https://github.com/nikhil8v/invoice-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/nikhil8v/invoice-checker/actions/workflows/ci.yml)

![The review page: table salt was billed at ₹24.00 but ordered at ₹22.00, an extra cost of ₹132.00](docs/images/overcharge-review.png)

*A synthetic invoice in the demo. The shop ordered salt at ₹22.00 and was billed ₹24.00. The app shows the invoice, the
values it read, the ordered price and the extra cost. A person decides.*

## The problem

A small Indian shop buys from several suppliers. Checking each invoice against its order by hand is slow, so
overcharges, extra quantities and duplicate bills slip through. This app is for the owner or the accounts helper.

No shop owner has been interviewed yet. The process, the costliest mistakes and the requirements are assumptions, and
they are marked that way in [docs/discovery.md](docs/discovery.md).

## Key features

- Reads PDF, JPEG and PNG invoices into structured values with Gemini.
- Runs eleven checks in plain code, including price, quantity, duplicate, GST and total.
- Clears an invoice only when every check passes. Anything doubtful goes to a person, with the reasons.
- Records every step in an audit log that refuses changes and deletions.
- Processes uploads in the background through a job queue in Postgres.
- Runs a demo from recorded readings, with no API key.

## Technology stack

| Area | Tools |
|---|---|
| Language | Python 3.14, SQL |
| API and web page | FastAPI, Pydantic, Streamlit |
| Database and job queue | PostgreSQL |
| Model | Gemini API |
| PDFs and images | pypdfium2, Pillow |
| Quality and packaging | pytest, Ruff, GitHub Actions, uv, Docker Compose |

## Results

Every invoice here is a **synthetic invoice**. The readings are from one live run of `gemini-3.5-flash-lite` on 31
December 2026.

| Measure | Result |
|---|---|
| Header values read correctly, 20 development invoices | 280 of 280 |
| Lines with every value correct, same invoices | 94 of 94 |
| Development invoices given the expected result, from upload to decision | 20 of 20 |
| Checks alone, given the true values of all 80 invoices | 80 of 80 expected results |
| Accuracy of the model on the 60 test invoices | not measured yet |
| Trial with a shop owner | not measured yet |

**Read these with care.** The development invoices were used while building, are easy to read, and were made by the same
person as the app. They show that the parts work together, not how accurate it would be on real invoices. `make test` repeats
the first four rows from saved responses. Details are in [docs/evaluation.md](docs/evaluation.md).

## How it works

```mermaid
flowchart LR
    person([Shop owner or helper]) --> web[Web page<br/>Streamlit]
    web --> api[API<br/>FastAPI]
    api --> db[(Postgres<br/>invoices, orders,<br/>job queue, audit log)]
    api --> files[(Uploaded files)]
    worker[Worker] --> db
    worker --> files
    worker -->|reads the invoice| gemini[Gemini API<br/>or saved recordings]
```

1. **Upload.** The app checks the file's real type, size and page count, saves it, and queues a job.
2. **Read.** A worker asks the model for the printed values as text. Anything it can't see must come back empty.
3. **Check.** Ordinary code finds the order, matches each item and runs eleven checks.
4. **Clear or review.** The invoice is cleared if everything matches. Otherwise a person sees it with the reasons.
5. **Decide.** The person corrects values, confirms item names, and approves or rejects. Every step is recorded.

More diagrams, including the states and the tables, are in [docs/architecture.md](docs/architecture.md).

### Who does what

| | |
|---|---|
| **The model** | Only copies what is printed. It never calculates, compares or decides. |
| **Code** | Does every calculation and comparison, using exact decimals. |
| **A person** | Makes every decision on a doubtful invoice. |

### When an invoice is cleared without a person

All of these must be true:

- Every check was done and passed.
- Every item matched by the supplier's exact code, or by a name that a person confirmed earlier.
- The file is a digital PDF, and each important value is also found in the PDF's own text. An item's values must all be
  on the same row.

Photos and scans always go to a person. **Cleared means only that the invoice matched its order. It never means paid.**

### The eleven checks

| Check | What it catches |
|---|---|
| Duplicate | The same supplier, financial year and invoice number, however the number is typed |
| Order | A missing, unknown or closed order |
| Supplier | A GSTIN that isn't the ordered supplier's |
| Item | An item that isn't on the order, or a name nobody has confirmed |
| Unit | Cases against pieces, when the order gives no pack size |
| Quantity | More than was ordered, counting earlier invoices for the same order |
| Price | A price above or below the order |
| Line amount | Quantity × price − discount that doesn't add up |
| Tax | The wrong amount or rate, or IGST mixed with CGST and SGST |
| Total | Lines, charges, tax and round-off that don't add up |
| Required details | A missing value, or a GSTIN with a wrong format or check digit |

The allowed rounding differences are in [config/shop.yaml](config/shop.yaml).

## Quick start

You need [uv](https://docs.astral.sh/uv/), `make`, and either Docker with Compose or Podman with `podman-compose`.

```
git clone https://github.com/nikhil8v/invoice-checker.git
cd invoice-checker
make setup
make demo
```

Open http://localhost:8501 and type any name on the left. The demo needs **no API key**. It loads sample orders and
eight invoices: a correct one, an overcharge, a duplicate, an item that wasn't ordered, a unit mismatch, a wrong total,
a photo and a failed reading. Their readings are recorded, and the failed one is made up for the demo.

### With live reading

1. Create a free key in [Google AI Studio](https://aistudio.google.com/), in a project with **no billing account**.
2. Copy `.env.example` to `.env` and put the key in it.
3. Set `GEMINI_REQUESTS_PER_MINUTE` below the limit that AI Studio shows for your project.
4. Run `make run`.

> **Never upload a real invoice when using the free tier.** Google's
> [terms](https://ai.google.dev/gemini-api/terms) say not to submit sensitive, confidential or personal information to
> the unpaid service, and that people may read what is sent.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Install everything |
| `make demo` | Start the app with sample orders and 8 invoices. No key needed |
| `make run` | Start the app with live Gemini reading |
| `make check FILE="path/to/invoice.pdf"` | Read and check one invoice in the terminal. Nothing is saved |
| `make samples` | Create the synthetic invoices again |
| `make record` | Read the development invoices with Gemini again and save the responses. Needs a key |
| `make test` | Run the tests. Starts the database first |
| `make lint` | Run the code checks |
| `make logs` | Show what the worker and API are doing |
| `make backup` | Save the database and uploaded files in `storage/backups` |
| `make restore FOLDER="..."` | Replace the app's data with a backup, after asking |
| `make stop` | Stop the containers and keep the data |
| `make reset` | Delete the app's local data, after asking |

### Environment variables

All are optional for the demo and the tests.

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | none | Your free Gemini key. Needed for `make run` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | The model that reads invoices |
| `GEMINI_REQUESTS_PER_MINUTE` | `10` | The app's own speed limit |

## Testing

`make test` starts the database and runs 203 unit and integration tests. They cover the eleven checks, the upload limits,
the job queue, the audit log and the full path from upload to decision. Saved model responses are replayed, so no key is
needed. GitHub Actions runs the code checks and tests on every pull request and every push to `main`.

## Folder structure

```
invoice-checker/
├── config/shop.yaml          # tolerances and shop details
├── docs/
│   ├── discovery.md          # the problem, assumptions and requirements
│   ├── architecture.md       # diagrams of the system, states and tables
│   ├── decisions.md          # choices, reasons and trade-offs
│   ├── evaluation.md         # what was measured, and what wasn't
│   ├── user-guide.md         # for the shop
│   └── runbook.md            # what to do when something breaks
├── evals/
│   ├── recordings/           # saved model responses
│   ├── record.py             # reads sample invoices with Gemini and saves the responses
│   └── accuracy.py           # compares readings with the true values
├── sample_data/              # synthetic orders, invoices and true values
├── sql/schema.sql            # every table, and the audit log's protection
├── src/invoice_checker/
│   ├── api.py                # web service
│   ├── worker.py             # takes jobs and reads invoices
│   ├── reader.py             # Gemini and recorded readers
│   ├── prompts/read_v1.txt
│   ├── normalise.py          # text to dates and exact decimals
│   ├── match.py              # invoice items to order items
│   ├── checks.py             # one small function for each check
│   ├── pdf_text.py           # finds the read values in the PDF's own text
│   ├── workflow.py           # states, clearing and review
│   ├── orders.py             # order CSV import
│   ├── files.py              # upload checks and storage
│   ├── export.py             # CSV export
│   ├── store.py              # all database access
│   ├── settings.py
│   └── cli.py                # terminal commands
├── tests/                    # unit and integration tests
├── tools/                    # makes the samples, runs the containers, backs up and restores
├── web/app.py                # the web page
├── docker-compose.yml
├── Dockerfile
└── Makefile
```

## What went wrong, and what changed

- **The order was hidden.** On the first review page, the ordered price was off the right edge of the table and the
  invoice picture was too small to read. Handling the demo invoices in a browser showed it. The items table is now full
  width, and blank margins are cut from the picture.
- **The model corrected a spelling.** It read the printed "Chilli Powder" as "Chili Powder" in an early test. The prompt
  now says not to correct spelling. It is also why a person must confirm each new item name.
- **Saving was slow for an unexpected reason.** Tests with 60 invoices were slow, and the database was the obvious
  suspect. A profile showed that queries were quick, but each batch insert waited about 44 ms however few rows it had.
  Plain inserts fixed it.

## Main decisions

| Decision | Cost |
|---|---|
| Code does every check, not the model | Every rule is written by hand |
| Values are confirmed in the PDF's own text, with no confidence score | Photos and scans always need a person |
| Postgres is also the job queue | The worker asks for work every second |
| Similar item names are only suggested | A person confirms each new name once |

The reasons are in [docs/decisions.md](docs/decisions.md). For using the app, see the
[guide for the shop](docs/user-guide.md) and the [runbook](docs/runbook.md).

## Limits

- **Accuracy isn't proven.** The model hasn't been scored on the 60 test invoices or on any real one.
- **Not deployed, and not ready for real invoices.** The free Gemini tier must not be sent real business documents.
- **Not tax advice.** The app compares tax with the order and the printed rate. It doesn't know the legal rate.
- **No login.** The reviewer's name is typed in, so it shows who claimed to act and doesn't prove it. The app only
  listens on your own computer.
- **The audit log** refuses changes and deletions, but a database administrator could remove that protection.
- **Deliveries aren't checked.** The app knows what was ordered and billed, but not what arrived.
- **Scope.** English GST tax invoices in rupees, as PDF, JPEG or PNG, up to 5 pages. No handwriting or credit notes.

## Future improvements

1. Score the model on the 60 test invoices and publish the result.
2. Try the app with a shop owner and correct the assumptions.
3. Before real use: logins, scheduled and encrypted backups, a way to delete old data, and a paid or local model whose
   terms allow business documents.

## Licence

[MIT](LICENSE)
