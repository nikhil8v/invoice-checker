"""Read orders from a CSV file. A file with any mistake is refused as a whole."""

import csv
import io
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from invoice_checker.normalise import clean_text, gstin_problem, make_key, parse_date, parse_number, simplify_unit

REQUIRED = [
    "order_number", "supplier_name", "supplier_gstin", "order_date", "status", "item_code", "description",
    "quantity", "unit", "unit_price", "tax_rate",
]  # fmt: skip
OPTIONAL = ["supplier_item_code", "pack_unit", "piece_unit", "pack_size"]


@dataclass(frozen=True)
class OrderLine:
    item_code: str
    supplier_item_code: str | None
    description: str
    quantity: Decimal
    unit: str
    unit_price: Decimal
    tax_rate: Decimal
    # One pack_unit holds pack_size piece_units. All three are given, or none.
    pack_unit: str | None = None
    piece_unit: str | None = None
    pack_size: Decimal | None = None
    line_id: int | None = None  # set once saved


@dataclass
class Order:
    order_number: str
    supplier_name: str
    supplier_gstin: str
    order_date: date
    status: str
    lines: list[OrderLine] = field(default_factory=list)
    order_id: int | None = None
    supplier_id: int | None = None


class OrderFileError(Exception):
    """The file was refused. `problems` lists each row and reason."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def read_rows(content: bytes) -> list[dict[str, str | None]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise OrderFileError(["The file isn't UTF-8 text. In Excel, save it as 'CSV UTF-8'."]) from None
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    try:
        headings = [(name or "").strip().lower() for name in reader.fieldnames or []]
        missing = [name for name in REQUIRED if name not in headings]
        if missing:
            raise OrderFileError([f"Row 1: missing column {name}" for name in missing])
        repeated = {name for name in headings if headings.count(name) > 1}
        if repeated:
            raise OrderFileError([f"Row 1: column {name} appears twice" for name in sorted(repeated)])
        reader.fieldnames = headings
        rows = list(reader)
    except csv.Error as error:
        raise OrderFileError([f"Row {reader.line_num}: {error}"]) from None
    if not rows:
        raise OrderFileError(["The file has no orders in it."])
    return rows


def read_line(row: dict, problems: list[str]) -> OrderLine | None:
    """Read the item on one row, adding a message for each mistake."""
    before = len(problems)
    numbers = {}
    for name in ("quantity", "unit_price", "tax_rate"):
        numbers[name] = parse_number(row[name])
        if row[name] and numbers[name] is None:
            problems.append(f"{name} '{row[name]}' isn't a number")
        elif numbers[name] is not None and (numbers[name] < 0 or (name == "quantity" and numbers[name] == 0)):
            problems.append(f"{name} must be more than zero" if name == "quantity" else f"{name} can't be negative")
    pack = [row.get("pack_unit"), row.get("piece_unit"), row.get("pack_size")]
    pack_size = parse_number(pack[2])
    if any(pack):
        if not all(pack):
            problems.append("pack_unit, piece_unit and pack_size must all be filled in, or all be empty")
        elif pack_size is None or pack_size <= 0:
            problems.append(f"pack_size '{pack[2]}' must be a number above zero")
        elif simplify_unit(row["unit"]) not in (simplify_unit(pack[0]), simplify_unit(pack[1])):
            problems.append(f"unit '{row['unit']}' must be the same as pack_unit or piece_unit")
    if len(problems) > before or any(not row[name] for name in REQUIRED):
        return None
    return OrderLine(
        item_code=row["item_code"], supplier_item_code=row.get("supplier_item_code"), description=row["description"],
        unit=row["unit"], pack_unit=pack[0], piece_unit=pack[1], pack_size=pack_size, **numbers,
    )  # fmt: skip


def parse_orders(content: bytes) -> list[Order]:
    """Read every order, or raise OrderFileError with all the problems found."""
    orders: dict[str, Order] = {}
    all_problems = []
    for number, raw in enumerate(read_rows(content), 2):  # row 1 is the headings
        if None in raw:
            all_problems.append(f"Row {number}: has more values than there are columns")
            continue
        row = {name: clean_text(value) for name, value in raw.items()}
        problems = [f"{name} is empty" for name in REQUIRED if not row[name]]
        gstin = (row["supplier_gstin"] or "").upper()
        if gstin and gstin_problem(gstin):
            problems.append(f"supplier_gstin '{gstin}' {gstin_problem(gstin)}")
        day = parse_date(row["order_date"])
        if row["order_date"] and not day:
            problems.append(f"order_date '{row['order_date']}' isn't a date such as 2026-04-05 or 05/04/2026")
        status = (row["status"] or "").lower()
        if status not in ("", "open", "closed"):
            problems.append(f"status '{row['status']}' must be open or closed")
        line = read_line(row, problems)
        if not problems and line and day:
            order = orders.setdefault(
                make_key(row["order_number"]), Order(row["order_number"], row["supplier_name"], gstin, day, status)
            )
            if (order.supplier_gstin, order.order_date, order.status) != (gstin, day, status):
                problems.append(f"order {row['order_number']} has a different supplier, date or status on another row")
            elif any(other.item_code == line.item_code for other in order.lines):
                problems.append(f"item {line.item_code} is already on order {row['order_number']}")
            order.lines.append(line)
        all_problems += [f"Row {number}: {problem}" for problem in problems]
    if all_problems:
        raise OrderFileError(all_problems)
    return list(orders.values())
