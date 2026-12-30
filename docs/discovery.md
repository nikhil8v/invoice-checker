# Discovery

This records what we believe about the shop's problem before building anything.

**No shop owner has been interviewed yet.** Everything marked **Assumption** is our own reasoning, not
something a shop told us.

## Who it is for

The owner or accounts helper of a small Indian shop that buys from several suppliers.

| Person | What they do today | Status |
|---|---|---|
| Owner | Orders stock, agrees prices, approves payment, settles disputes with suppliers | Assumption |
| Accounts helper | Collects bills, compares them with orders, enters them for accounts | Assumption |
| Supplier | Sends goods with a printed or PDF tax invoice | Assumption |

In many small shops the owner and the helper are the same person. (Assumption)

## The current process

All of these steps are assumptions.

1. The owner orders by phone, message or a salesperson's visit, and notes the order in a book or spreadsheet.
2. Goods arrive with an invoice, or the invoice comes later as a PDF or a photo.
3. The helper looks for the matching order and compares items, quantities and prices by eye.
4. They check the total with a calculator, if there is time.
5. Anything odd means a call to the supplier. Otherwise the bill waits for payment.

## Which mistakes cost the most

The order is an assumption and should be the first thing a shop owner corrects.

| Rank | Mistake | Why it hurts |
|---|---|---|
| 1 | The same bill is paid twice | The whole amount is lost until someone notices |
| 2 | Price is higher than agreed | Small on each item, but repeats on every order |
| 3 | More is billed than was ordered, or an item was never ordered | The shop pays for stock it didn't want |
| 4 | Cases are confused with pieces | One error can multiply the cost many times |
| 5 | Tax or total is added up wrongly | Overpayment, and trouble in the accounts later |
| 6 | Supplier GSTIN is wrong or missing | The shop may have trouble with its tax records |

Short **deliveries** are not on this list. The app compares an invoice with an order, and has no record of what
arrived.

## Questions for a shop owner

Nobody has answered these yet. Until someone does, we build on the assumption beside each one.

| # | Question | Assumption until answered |
|---|---|---|
| 1 | How many supplier invoices do you get in a week, and from how many suppliers? | 10 to 40, from 5 to 15 suppliers |
| 2 | How do they arrive: paper, PDF, photo or message? | A mix. About a third are photos or scans |
| 3 | Where do you write down what you ordered and the agreed price? | A spreadsheet that can be saved as CSV |
| 4 | Do suppliers print your order number on the invoice? | Usually. If it is missing, a person picks the order |
| 5 | Who checks the invoice, and how long does each one take? | The owner or one helper, about 5 minutes |
| 6 | Tell me about the last wrong bill. What was wrong, and how did you find out? | An overcharge, found by chance |
| 7 | Do suppliers use the same item names and codes as you? | No. Names differ, and codes are often the supplier's own |
| 8 | Do you order in cases and get billed in pieces, or the other way round? | Sometimes, and the pack size isn't always written down |
| 9 | Does one order arrive on several invoices? | Yes, when stock is short |
| 10 | What small difference would you ignore? | ₹0.05 on a line and ₹1.00 on the whole invoice |
| 11 | If a price is lower than agreed, do you want to know? | Yes. It may be a mistake that is corrected later |
| 12 | What would make you stop using a tool like this? | Too many false alarms, or more typing than now |

## Requirements

| # | Requirement | Comes from |
|---|---|---|
| R1 | Accept PDF, JPEG and PNG up to 5 pages | Q2 |
| R2 | Import orders from CSV, and explain any bad row | Q3 |
| R3 | Compare item, unit, quantity, price and tax rate with the order | Mistakes 2, 3, 4 |
| R4 | Check the invoice's own arithmetic | Mistake 5 |
| R5 | Detect a bill already received, even if the number is typed differently | Mistake 1 |
| R6 | Handle several invoices for one order | Q9 |
| R7 | Never guess a pack size or an item match. Ask a person and remember the item name they confirm | Q7, Q8 |
| R8 | Say in plain words and rupees what is wrong | Q6, Q12 |
| R9 | Show the biggest money problem first | Mistakes ranking |
| R10 | Let a person correct any value, and record who changed what | Audit need (assumption) |
| R11 | Clear an invoice without a person only when everything matches and the reading is confirmed by the PDF's own text | Q12, main rule |
| R12 | Export accepted invoices as CSV | Q5 |

"Cleared" means the invoice matched its order. It never means paid.

## Facts checked against a source

- An invoice number is a "consecutive serial number ... unique for a financial year". The duplicate check therefore
  uses supplier, financial year and number.
  ([CBIC invoice rules](https://cbic-gst.gov.in/gst-invoice-rules.html))
- The fourth letter of a PAN shows the type of holder. The Income Tax Department lists P, C, H, F, A, T, B, L, J and
  G. `Z` is not one of them, so the GSTINs in this repository should not belong to a real business.
  ([PAN tutorial](https://incometaxindia.gov.in/Tutorials/1.Permanent%20Account%20Number%20%28PAN%29.pdf))
- Google's unpaid Gemini terms say: "Do not submit sensitive, confidential, or personal information to the Unpaid
  Services", and that human reviewers may read the input. Only synthetic invoices may be sent.
  ([terms](https://ai.google.dev/gemini-api/terms))
