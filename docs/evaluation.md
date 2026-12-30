# Evaluation

All results are on **synthetic invoices**.

## Phase 0: can the model read an invoice at all?

Three invoices, one run with `gemini-3.5-flash-lite` on 31 December 2026. This was a feasibility check, not a
measure of accuracy.

| Invoice | Values correct | Time | Difference |
|---|---|---|---|
| Clean PDF | 49 of 49 | 6.3 s | None |
| Busy PDF, 9 lines, discounts, mixed tax | 94 of 94 | 11.8 s | None |
| Poor photo | 48 of 49 | 6.5 s | Printed "Chilli Powder 500 g", read as "Chili Powder 500 g" |

The photo leaves out the buyer's GSTIN on purpose, and the model correctly returned nothing for it. The one error
was a "corrected" spelling, although the prompt asks for text exactly as printed.

## Phase 2: the sample invoices

Everything is synthetic: business names, addresses, phone numbers, GSTINs and prices. `tools/make_samples.py` made the
files and shares no code with the app. The finished files are committed, because making them again can change their
bytes.

| | Development | Test |
|---|---|---|
| Used for | Tuning the prompt and the checks | Scoring only |
| Invoices | 20 | 60 |
| Digital PDFs / images | 13 / 7 | 40 / 20 |
| Correct / with one planted mistake | 9 / 11 | 30 / 30 |
| Layouts | 4 | 6, of which 2 are never seen in development |
| Expected to be cleared | 6 | 18 |

- Images are generated from the PDFs with tilt, perspective, shadow, blur, noise and JPEG compression.
- Every check has at least 2 planted mistakes in the test set.
- Correct invoices include harmless oddities: rounding by line, an unrounded total, partial deliveries, pack
  conversions, units spelled differently, item names worded differently, two pages, the same number in two financial
  years, and text that tries to instruct the app.
- Invoices are processed in file-name order from an empty database. Duplicates and partial deliveries depend on what
  came before.
- `sample_data/orders/*_confirmed_names.csv` holds supplier wordings that a person is taken to have confirmed earlier.
- A correct invoice can still be expected to go to a person, because it is a photo or has an unconfirmed name.

**Known limits of this set.** The same author wrote the invoices and the app, each mistake is planted alone, and
generated photos are cleaner than many real ones.

### Checked by a person

| What | Status |
|---|---|
| 15 test invoices compared with their recorded answers | Done by the project owner on 31 December 2026. All 15 matched |
| 5 generated images replaced with phone photos | Not done. All 20 images are generated |

## Phase 3: the checks, without a model

Given the true values, all 80 invoices got their expected result: the right state and exactly the right failing checks.
This tests the rules, not the reading. It is repeated on every test run.

## Phase 4: reading the development invoices

One live run with `gemini-3.5-flash-lite` and prompt `read_v1` on 31 December 2026. All 20 answers were valid.

| Measure | Result |
|---|---|
| Header values read correctly | 280 of 280 |
| Lines with every value correct | 94 of 94 |
| Invoices given the expected result | 20 of 20 |

The prompt was not changed after this run. A perfect score mostly shows that these invoices are easy to read, so it
says little about harder ones. The test set is scored separately.

`make test` replays these saved readings and fails if the results change.

## Not done

- **The 60 test invoices haven't been read by the model.** They are only used to test the checks with their true values.
  There is no accuracy, false-alarm, speed or cost figure for them.
- **Nobody outside the project has used the app.** No time saving is claimed.
- **No real invoice has been tried.**
