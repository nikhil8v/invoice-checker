"""Look for the model's values in a digital PDF's own text.

A quantity of '5' appears somewhere on almost any page, so a line's values must all be on the same row, and
each row is used only once.
"""

import re

import pypdfium2 as pdfium

from invoice_checker.files import PDFIUM_LOCK

HEADER_VALUES = [
    "invoice_number", "invoice_date", "supplier_gstin", "order_number", "cgst_total", "sgst_total", "igst_total",
    "other_charges", "round_off", "grand_total",
]  # fmt: skip
LINE_VALUES = ["item_code", "quantity", "unit_price", "discount", "taxable_amount", "tax_rate"]


def words(text: str) -> list[str]:
    """Split text into words, without currency signs, brackets or a final comma or full stop."""
    text = re.sub(r"₹|\bRs\.?|\bINR\b", " ", text.upper(), flags=re.IGNORECASE)
    parts = (re.sub(r"[.,;]+$", "", part) for part in re.split(r"[\s:|()]+", text))
    return [part for part in parts if part]


def group_into_rows(pieces: list[tuple[float, float, float, str]]) -> list[list[str]]:
    """Group (middle, height, left, text) pieces that sit at the same height on the page."""
    rows: list[list[tuple]] = []
    for piece in sorted(pieces, key=lambda piece: -piece[0]):
        # Text belongs to the same row if its middle is within half a letter's height.
        if rows and rows[-1][0][0] - piece[0] < max(piece[1], rows[-1][0][1]) / 2:
            rows[-1].append(piece)
        else:
            rows.append([piece])
    return [words(" ".join(piece[3] for piece in sorted(row, key=lambda piece: piece[2]))) for row in rows]


def read_rows(content: bytes) -> list[list[str]]:
    """Return the words on each printed row, from top to bottom."""
    rows = []
    with PDFIUM_LOCK:
        document = pdfium.PdfDocument(content)
        try:
            for page in document:
                text_page = page.get_textpage()
                pieces = []
                for index in range(text_page.count_rects()):
                    left, bottom, right, top = text_page.get_rect(index)
                    text = text_page.get_text_bounded(left, bottom, right, top)
                    pieces.append(((bottom + top) / 2, top - bottom, left, text))
                rows += group_into_rows(pieces)
        finally:
            document.close()
    return rows


def contains(row: list[str], value: str) -> bool:
    """True if the value's words appear in the row, together and in order."""
    wanted = words(value)
    return bool(wanted) and any(row[i : i + len(wanted)] == wanted for i in range(len(row) - len(wanted) + 1))


def values_not_found(raw: dict, content: bytes) -> list[str]:
    """Name each important value that the PDF's own text doesn't confirm."""
    rows = read_rows(content)
    missing = [name for name in HEADER_VALUES if raw.get(name) and not any(contains(row, raw[name]) for row in rows)]
    unused = list(rows)
    for number, line in enumerate(raw.get("lines") or [], 1):
        # A line without a code is matched by its name, so then the name matters too.
        names = LINE_VALUES if line.get("item_code") else [*LINE_VALUES, "description"]
        values = [line[name] for name in names if line.get(name)]
        row = next((row for row in unused if all(contains(row, value) for value in values)), None)
        if row is None:
            missing.append(f"line {number}")
        else:
            unused.remove(row)
    return missing
