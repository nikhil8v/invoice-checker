"""Write accepted invoices as CSV, safe to open in a spreadsheet."""

import csv
import io

COLUMNS = [
    "invoice_id", "state", "supplier_name", "supplier_gstin", "invoice_number", "invoice_date", "order_number",
    "taxable_total", "other_charges", "cgst_total", "sgst_total", "igst_total", "round_off", "grand_total",
]  # fmt: skip


def safe_cell(value: object) -> object:
    """A spreadsheet runs text that starts with these characters as a formula, so put a quote in front.

    Numbers from the database aren't text and stay as they are, including negative ones.
    """
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def make_csv(rows: list[dict]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([safe_cell(row[name]) for name in COLUMNS])
    return output.getvalue().encode("utf-8-sig")  # the mark at the start helps Excel read ₹ and names
