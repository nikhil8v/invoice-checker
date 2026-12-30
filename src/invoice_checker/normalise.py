"""Turn printed text into dates, exact decimals and comparable names.

Anything that can't be understood becomes None. It is never guessed.
"""

import re
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

PAISE = Decimal("0.01")
BASE36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_PATTERN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]")
NUMBER_PATTERN = re.compile(r"-?(\d+|\d{1,3}(,\d{2,3})*,\d{3})(\.\d+)?")
DATE_FORMATS = ["%d %m %Y", "%d %m %y", "%d %b %Y", "%d %b %y", "%d %B %Y", "%d %B %y", "%Y %m %d"]

# Different ways of writing the same unit. Units that aren't listed are compared as written.
UNIT_NAMES = {
    "PCS": ["PC", "PCS", "PIECE", "PIECES", "NO", "NOS", "NUMBER", "NUMBERS", "EA", "EACH", "UNIT", "UNITS"],
    "PKT": ["PKT", "PKTS", "PACKET", "PACKETS"],
    "BTL": ["BTL", "BTLS", "BOTTLE", "BOTTLES"],
    "BAG": ["BAG", "BAGS"],
    "BOX": ["BOX", "BOXES"],
    "CASE": ["CASE", "CASES", "CS"],
    "KG": ["KG", "KGS", "KILOGRAM", "KILOGRAMS"],
}
UNIT_LOOKUP = {name: unit for unit, names in UNIT_NAMES.items() for name in names}


@dataclass
class Line:
    line_number: int
    item_code: str | None = None
    description: str | None = None
    hsn: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    discount_percent: Decimal | None = None
    discount_amount: Decimal | None = None
    taxable_amount: Decimal | None = None
    tax_rate: Decimal | None = None


@dataclass
class Invoice:
    supplier_name: str | None = None
    supplier_gstin: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    order_number: str | None = None
    taxable_total: Decimal | None = None
    cgst_total: Decimal | None = None
    sgst_total: Decimal | None = None
    igst_total: Decimal | None = None
    other_charges: Decimal | None = None
    other_charges_tax_rate: Decimal | None = None
    round_off: Decimal | None = None
    grand_total: Decimal | None = None
    lines: list[Line] = field(default_factory=list)


HEADER_FIELDS = [item.name for item in fields(Invoice) if item.name != "lines"]
LINE_FIELDS = [item.name for item in fields(Line)]


def clean_text(text: str | None) -> str | None:
    """Trim and join extra spaces. Empty text becomes None."""
    return " ".join(text.split()) or None if text else None


def parse_number(text: str | None) -> Decimal | None:
    """Read an amount such as '₹1,23,456.00', 'Rs. 48/-' or '(-) 0.26'."""
    if not text:
        return None
    value = re.sub(r"\s|₹|INR|Rs\.?|/-$", "", text, flags=re.IGNORECASE).replace("−", "-").replace("(-)", "-")
    if value.startswith("(") and value.endswith(")"):  # accountants write negatives in brackets
        value = "-" + value[1:-1]
    value = value.removeprefix("+")
    return Decimal(value.replace(",", "")) if NUMBER_PATTERN.fullmatch(value) else None


def parse_percent(text: str | None) -> Decimal | None:
    return parse_number(text.replace("%", "")) if text else None


def parse_discount(text: str | None) -> tuple[Decimal | None, Decimal | None]:
    """Return (percent, amount). A discount is one or the other."""
    if text and "%" in text:
        return parse_percent(text), None
    return None, parse_number(text)


def parse_date(text: str | None) -> date | None:
    """Read a date with the day first, as printed in India."""
    if not text:
        return None
    value = " ".join(re.split(r"[\s/.,\-]+", text.strip()))
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).date()
        except ValueError:
            continue
    return None


def make_key(text: str | None) -> str:
    """Drop case, spaces and punctuation, so 'ZFD/26-27/0418' equals 'zfd 26-27 0418'."""
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def simplify_name(text: str | None) -> str:
    """Drop case and punctuation but keep word breaks, so '1 25 g' never equals '12 5 g'."""
    return " ".join(re.findall(r"[^\W_]+", (text or "").upper()))


def simplify_unit(text: str | None) -> str:
    name = simplify_name(text)
    return UNIT_LOOKUP.get(name, name)


def financial_year(day: date) -> str:
    """India's financial year starts on 1 April: 27 March 2026 is in 2025-26."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02}"


def gstin_problem(gstin: str) -> str | None:
    """Say what is wrong with a GSTIN's format or check digit, or None if it is fine."""
    if not GSTIN_PATTERN.fullmatch(gstin):
        return "doesn't have the format of a GSTIN"
    total = 0
    for position, character in enumerate(gstin[:14]):
        product = BASE36.index(character) * (1 if position % 2 == 0 else 2)
        total += product // 36 + product % 36
    if gstin[14] != BASE36[-total % 36]:
        return "has a wrong check digit, so at least one character is wrong"
    return None


def rupees(amount: Decimal) -> str:
    """Show money with Indian commas, such as ₹1,23,456.00."""
    sign = "-" if amount < 0 else ""
    whole, paise = str(abs(amount).quantize(PAISE, ROUND_HALF_UP)).split(".")
    head, tail = whole[:-3], whole[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return f"{sign}₹{head + ',' if head else ''}{tail}.{paise}"


def plain(number: Decimal) -> str:
    """Show a quantity or percent without extra zeros."""
    return f"{number.normalize():f}"


def normalise_line(number: int, raw: dict) -> Line:
    percent, amount = parse_discount(raw.get("discount"))
    return Line(
        line_number=number,
        item_code=clean_text(raw.get("item_code")),
        description=clean_text(raw.get("description")),
        hsn=clean_text(raw.get("hsn")),
        quantity=parse_number(raw.get("quantity")),
        unit=clean_text(raw.get("unit")),
        unit_price=parse_number(raw.get("unit_price")),
        discount_percent=percent,
        discount_amount=amount,
        taxable_amount=parse_number(raw.get("taxable_amount")),
        tax_rate=parse_percent(raw.get("tax_rate")),
    )


def normalise_invoice(raw: dict) -> Invoice:
    """Turn the text values from a reading, or from the review form, into typed values."""
    values = {}
    for name in HEADER_FIELDS:
        text = raw.get(name)
        if name == "invoice_date":
            values[name] = parse_date(text)
        elif name == "other_charges_tax_rate":
            values[name] = parse_percent(text)
        elif name.endswith("_total") or name in ("other_charges", "round_off"):
            values[name] = parse_number(text)
        elif name.endswith("_gstin"):
            values[name] = (re.sub(r"\s", "", text).upper() or None) if text else None
        else:
            values[name] = clean_text(text)
    lines = [normalise_line(number, line) for number, line in enumerate(raw.get("lines") or [], 1)]
    return Invoice(**values, lines=lines)


def unreadable_values(raw: dict, invoice: Invoice) -> list[str]:
    """Name each value that has text but couldn't be understood, such as a total of '15,6?2'."""
    names = [name for name in HEADER_FIELDS if (raw.get(name) or "").strip() and getattr(invoice, name) is None]
    for line, raw_line in zip(invoice.lines, raw.get("lines") or [], strict=True):
        for name, text in raw_line.items():
            if name == "discount":
                understood = line.discount_percent is not None or line.discount_amount is not None
            else:
                understood = getattr(line, name) is not None
            if (text or "").strip() and not understood:
                names.append(f"line {line.line_number} {name}")
    return names


def as_text(invoice: Invoice) -> dict:
    """The opposite of normalise_invoice: the saved values as text for the review form."""

    def text(name: str, value: object) -> str | None:
        if value is None or isinstance(value, str):
            return value
        if isinstance(value, date):
            return value.strftime("%d/%m/%Y")
        if name.endswith("tax_rate"):
            return f"{plain(value)}%"
        return plain(value) if name == "quantity" else f"{value:f}"

    values: dict = {name: text(name, getattr(invoice, name)) for name in HEADER_FIELDS}
    values["lines"] = []
    for line in invoice.lines:
        row = {name: text(name, getattr(line, name)) for name in LINE_FIELDS if not name.startswith("discount")}
        del row["line_number"]
        percent = line.discount_percent
        row["discount"] = f"{plain(percent)}%" if percent is not None else text("discount", line.discount_amount)
        values["lines"].append(row)
    return values
