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
