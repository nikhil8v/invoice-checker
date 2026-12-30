"""Compare what the model read with the true printed values."""

from dataclasses import dataclass, field

from invoice_checker.normalise import (
    make_key,
    parse_date,
    parse_discount,
    parse_number,
    parse_percent,
    simplify_name,
    simplify_unit,
)
from invoice_checker.reader import ReadInvoice, ReadLine

HEADER = [name for name in ReadInvoice.model_fields if name != "lines"]
LINE = list(ReadLine.model_fields)


def same(name: str, truth: str | None, read: str | None) -> bool:
    """True if both mean the same. '1,250.00' equals '1250.00', but 'Chili' isn't 'Chilli'."""
    if truth is None or read is None:
        return truth is None and not read
    if name == "invoice_date":
        return parse_date(truth) == parse_date(read)
    if name in ("tax_rate", "other_charges_tax_rate"):
        return parse_percent(truth) == parse_percent(read)
    if name == "discount":
        return parse_discount(truth) == parse_discount(read)
    if name in ("description", "supplier_name"):
        return simplify_name(truth) == simplify_name(read)
    if name == "unit":
        return simplify_unit(truth) == simplify_unit(read)
    if name in ("item_code", "invoice_number", "order_number", "hsn") or name.endswith("gstin"):
        return make_key(truth) == make_key(read)
    return parse_number(truth) == parse_number(read)


@dataclass
class Comparison:
    header_right: int = 0
    header_count: int = len(HEADER)
    lines_right: int = 0
    line_count: int = 0
    differences: list[str] = field(default_factory=list)


def compare(truth: dict, read: dict) -> Comparison:
    """Count right header values and fully right lines, and list every difference."""
    result = Comparison()
    for name in HEADER:
        if same(name, truth[name], read[name]):
            result.header_right += 1
        else:
            result.differences.append(f"{name}: printed {truth[name]!r}, read {read[name]!r}")
    result.line_count = max(len(truth["lines"]), len(read["lines"]))  # an invented line counts as wrong
    for number in range(result.line_count):
        if number >= len(read["lines"]) or number >= len(truth["lines"]):
            result.differences.append(f"line {number + 1}: {'missed' if number >= len(read['lines']) else 'invented'}")
            continue
        true_line, read_line = truth["lines"][number], read["lines"][number]
        wrong = [name for name in LINE if not same(name, true_line[name], read_line[name])]
        result.lines_right += not wrong
        result.differences += [
            f"line {number + 1} {name}: printed {true_line[name]!r}, read {read_line[name]!r}" for name in wrong
        ]
    return result
