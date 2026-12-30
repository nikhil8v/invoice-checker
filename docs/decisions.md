# Decisions

Each one gives the choice, the reason and what it costs.

## Checks are code, not the model

**Choice.** The model only copies printed values as text. Ordinary code calculates and compares.

**Reason.** A check must give the same answer every time, explain itself and be testable at its exact limit. Code does
that. A model that sees a wrong total might also "helpfully" correct it, which would hide the mistake.

**Trade-off.** Every rule must be written by hand, and an unusual invoice goes to a person instead of being worked out.

## No confidence score

**Choice.** The app never asks the model how sure it is. For digital PDFs it looks for each important value in the PDF's
own text, and an item's values must all be on the same row.

**Reason.** A model's confidence is another guess by the same model, and it can be sure and wrong. The PDF's text is
independent evidence.

**Trade-off.** It can't prove that a value is in the right field: a due date copied as the invoice date is also in the
text. The arithmetic and order checks catch some of these. An item whose row is split over two lines goes to a person.

## Photos and scans are always reviewed

**Choice.** They are never cleared, even if every check passes. A PDF that is one large picture counts as a scan, even
if it has hidden text.

**Reason.** There is no independent text to compare with. Hidden text in a scan was itself read by a machine.

**Trade-off.** More work for a shop that receives mostly paper. The fields are already filled in, so it is comparing and
not typing.

## Postgres is the job queue

**Choice.** A `jobs` table, with `FOR UPDATE SKIP LOCKED` and a time limit on each job.

**Reason.** The invoice and its job are saved in one transaction, so neither can exist without the other. There is one
less system to run, and the queue can be read with SQL.

**Trade-off.** The worker asks for work every second instead of being told. That suits a shop with a few invoices a day,
and wouldn't suit thousands a minute.

## One invoice is accepted at a time

**Choice.** Clearing and approving take one shared database lock, then check everything again. A unique index also
refuses a second accepted copy of a bill.

**Reason.** Two invoices for one order could each look fine and together exceed it. One lock is easy to explain and
can't deadlock.

**Trade-off.** Approvals wait for each other for a few milliseconds.

## Similar names are only suggestions

**Choice.** Only an exact supplier code, or a name that a person confirmed, counts as a match.

**Reason.** Similarity can't be trusted here. On this project's own invented items, "Haldi Pwdr 200 g", which is
turmeric, scored 0.74 against *chilli* powder and 0.65 against turmeric.

**Trade-off.** A new supplier's names need confirming once each.

## The audit log can only be added to

**Choice.** A database trigger refuses updates, deletions and truncation. The model's original answer is kept apart from
the corrected values.

**Reason.** A record that the app can rewrite doesn't show who did what.

**Trade-off.** A database administrator could remove the trigger, and names are typed in without a login. It protects
against mistakes in the app, not against an attacker.

## Tests replay saved responses

**Choice.** Tests, CI and the demo replay real responses from Gemini. Each is tied to its model, prompt, answer
structure and file, and is refused if any of them changes.

**Reason.** Tests need no key or network, cost nothing and give the same result each time.

**Trade-off.** They don't notice if Gemini starts to answer differently. Reading the invoices again shows that.

## Synthetic invoices only

**Choice.** Every invoice, business and price is invented. GSTINs have correct check digits but use `Z` as the fourth
letter of the PAN, which is not a holder type the Income Tax Department uses.

**Reason.** Real invoices hold a business's prices and suppliers, and Google's free tier must not be sent confidential
information. The true values are also known exactly.

**Trade-off.** They are cleaner than real invoices. Results on them say little about real ones.

## Unit prices are compared before discount

**Choice.** The printed unit price is compared with the ordered price. The extra cost is shown after any discount.

**Reason.** Orders are assumed to hold the list price before tax and discount. This is an assumption to check with a
shop.

**Trade-off.** If a discount was agreed and is missing from the bill, the app doesn't notice.

## Not deployed

**Choice.** It runs on a laptop and is shown through the README and a demo that needs no key.

**Reason.** Hosting would need logins, backups, encryption and data deletion to be responsible, and none of that helps
to show the main idea.

**Trade-off.** Nobody can try it by opening a link.
