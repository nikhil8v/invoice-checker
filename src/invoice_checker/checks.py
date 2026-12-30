"""The eleven checks. Each is one small function that takes the facts and returns the problems it finds.

A check returns None when it can't be done, for example when there is no order to compare with. An invoice
is only cleared when every check was done and passed.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from invoice_checker.match import suggest
from invoice_checker.normalise import PAISE, Invoice, Line, gstin_problem, make_key, plain, rupees, simplify_unit
from invoice_checker.orders import Order, OrderLine
from invoice_checker.settings import Shop

ZERO = Decimal(0)
HUNDRED = Decimal(100)


@dataclass(frozen=True)
class AcceptedLine:
    """A line on an invoice that was already approved or cleared."""

    invoice_id: int
    order_line_id: int
    quantity: Decimal | None
    unit: str | None


@dataclass
class Facts:
    """Everything the checks need. Loaded before they run, so they never touch the database."""

    invoice: Invoice
    shop: Shop
    order: Order | None = None
    matches: dict[int, OrderLine] = field(default_factory=dict)  # by invoice line number
    accepted: list[AcceptedLine] = field(default_factory=list)
    supplier_known: bool = True
    duplicate_of: dict | None = None  # the other invoice's id and state


@dataclass(frozen=True)
class Problem:
    reason: str
    amount: Decimal | None = None  # positive means the shop would pay too much
    line: int | None = None
    field: str | None = None


@dataclass(frozen=True)
class CheckResult:
    check_name: str
    passed: bool
    reason: str
    amount_difference: Decimal | None = None
    line_number: int | None = None
    field: str | None = None


def convert(quantity: Decimal, unit: str | None, order_line: OrderLine) -> Decimal | None:
    """Turn a billed quantity into the order's unit. None if the order gives no conversion."""
    billed, ordered = simplify_unit(unit), simplify_unit(order_line.unit)
    if billed == ordered:
        return quantity
    if order_line.pack_size:
        pack, piece = simplify_unit(order_line.pack_unit), simplify_unit(order_line.piece_unit)
        if (billed, ordered) == (piece, pack):
            return quantity / order_line.pack_size
        if (billed, ordered) == (pack, piece):
            return quantity * order_line.pack_size
    return None


def gross_amount(line: Line) -> Decimal:
    return line.quantity * line.unit_price


def after_discount(line: Line) -> Decimal:
    """What the line should cost before tax."""
    gross = gross_amount(line)
    if line.discount_percent is not None:
        return gross * (HUNDRED - line.discount_percent) / HUNDRED
    return gross - (line.discount_amount or ZERO)


def check_duplicate(facts: Facts) -> list[Problem] | None:
    invoice = facts.invoice
    if not (facts.supplier_known and make_key(invoice.invoice_number) and invoice.invoice_date):
        return None
    if not facts.duplicate_of:
        return []
    other = facts.duplicate_of
    return [
        Problem(
            f"This supplier's invoice {invoice.invoice_number} was already received this financial year. "
            f"See invoice #{other['invoice_id']}.",
            invoice.grand_total,
            field="invoice_number",
        )
    ]


def check_order_found(facts: Facts) -> list[Problem]:
    number = facts.invoice.order_number
    if facts.order and facts.order.status == "closed":
        return [Problem(f"Order {facts.order.order_number} is closed.", field="order_number")]
    if facts.order:
        return []
    if not number:
        return [Problem("The invoice doesn't show an order number.", field="order_number")]
    return [Problem(f"There is no order with the number {number}.", field="order_number")]


def check_supplier(facts: Facts) -> list[Problem] | None:
    gstin = facts.invoice.supplier_gstin
    if not facts.order or not gstin:
        return None
    if gstin == facts.order.supplier_gstin:
        return []
    return [
        Problem(
            f"The invoice's GSTIN {gstin} isn't the one for {facts.order.supplier_name} "
            f"({facts.order.supplier_gstin}), who the order was placed with.",
            field="supplier_gstin",
        )
    ]


def check_item(facts: Facts) -> list[Problem] | None:
    if not facts.order:
        return None
    problems = []
    for line in facts.invoice.lines:
        if line.line_number in facts.matches:
            continue
        name = line.description or line.item_code or "This item"
        similar = suggest(line, facts.order.lines)
        if similar:
            reason = f"“{name}” isn't matched to the order yet. It may be “{similar[0].description}”."
        else:
            reason = f"“{name}” isn't on the order."
        problems.append(Problem(reason, line.taxable_amount, line.line_number, "description"))
    return problems


def check_unit(facts: Facts) -> list[Problem] | None:
    if not facts.order:
        return None
    problems = []
    for line in facts.invoice.lines:
        ordered = facts.matches.get(line.line_number)
        if ordered and line.unit and convert(Decimal(1), line.unit, ordered) is None:
            reason = f"Billed in {line.unit}, ordered in {ordered.unit}. The order doesn't say how many are in each."
            problems.append(Problem(reason, None, line.line_number, "unit"))
    return problems


def check_quantity(facts: Facts) -> list[Problem] | None:
    """Add up everything billed for each order line: on this invoice and on accepted ones."""
    if not facts.order:
        return None
    problems = []
    billed_here: dict[int, list[Line]] = defaultdict(list)
    for line in facts.invoice.lines:
        if line.line_number in facts.matches and line.quantity is not None:
            billed_here[facts.matches[line.line_number].line_id].append(line)
    for lines in billed_here.values():
        ordered, last = facts.matches[lines[0].line_number], lines[-1].line_number
        now = [convert(line.quantity, line.unit, ordered) for line in lines]
        if None in now:
            continue  # the unit check reports this
        earlier_lines = [item for item in facts.accepted if item.order_line_id == ordered.line_id]
        earlier = [convert(item.quantity, item.unit, ordered) for item in earlier_lines if item.quantity is not None]
        if None in earlier:
            reason = "An earlier invoice billed this item in a unit that can't be converted, so check the quantity."
            problems.append(Problem(reason, None, last, "quantity"))
            continue
        # Dividing by a pack size can leave a tiny remainder, so round to a millionth.
        extra = (sum(now, ZERO) + sum(earlier, ZERO) - ordered.quantity).quantize(Decimal("0.000001"))
        if extra > 0:
            reason = f"Billed {plain(sum(now, ZERO))} {ordered.unit}"
            if earlier:
                reason += f" and {plain(sum(earlier, ZERO))} on earlier invoices"
            reason += f", but {plain(ordered.quantity)} ordered. That is {plain(extra)} too many."
            problems.append(Problem(reason, (extra * ordered.unit_price).quantize(PAISE), last, "quantity"))
    return problems


def check_price(facts: Facts) -> list[Problem] | None:
    if not facts.order:
        return None
    problems = []
    for line in facts.invoice.lines:
        ordered = facts.matches.get(line.line_number)
        if not ordered or line.quantity is None or line.unit_price is None:
            continue
        in_order_units = convert(Decimal(1), line.unit, ordered)
        if in_order_units is None:
            continue  # the unit check reports this
        price = ordered.unit_price
        if in_order_units != 1:  # turn a case price into a piece price, or the other way round
            price = (price * in_order_units).quantize(PAISE, ROUND_HALF_UP)
        gross = gross_amount(line)
        share_paid = after_discount(line) / gross if gross else Decimal(1)
        difference = (line.unit_price - price) * line.quantity * share_paid
        if abs(difference) > facts.shop.line_tolerance:
            difference = difference.quantize(PAISE, ROUND_HALF_UP)
            effect = f"Extra cost {rupees(difference)}" if difference > 0 else f"Saving {rupees(-difference)}"
            reason = f"Billed {rupees(line.unit_price)} each, ordered at {rupees(price)}. {effect}."
            problems.append(Problem(reason, difference, line.line_number, "unit_price"))
    return problems


def check_line_sum(facts: Facts) -> list[Problem]:
    problems = []
    for line in facts.invoice.lines:
        if None in (line.quantity, line.unit_price, line.taxable_amount):
            continue  # the required fields check reports this
        due = after_discount(line)
        difference = line.taxable_amount - due
        if abs(difference) > facts.shop.line_tolerance:
            reason = f"Quantity × price less discount is {rupees(due)}, but the invoice says "
            reason += f"{rupees(line.taxable_amount)}."
            problems.append(Problem(reason, difference.quantize(PAISE), line.line_number, "taxable_amount"))
    return problems


def total_tax(invoice: Invoice) -> Decimal:
    return sum((x for x in (invoice.cgst_total, invoice.sgst_total, invoice.igst_total) if x), ZERO)


def check_tax(facts: Facts) -> list[Problem]:
    invoice, problems = facts.invoice, []
    for line in invoice.lines:
        ordered = facts.matches.get(line.line_number)
        if ordered and line.tax_rate is not None and line.tax_rate != ordered.tax_rate:
            reason = f"Tax is {plain(line.tax_rate)}%, but the order says {plain(ordered.tax_rate)}%."
            extra = (line.taxable_amount or ZERO) * (line.tax_rate - ordered.tax_rate) / HUNDRED
            problems.append(Problem(reason, extra.quantize(PAISE), line.line_number, "tax_rate"))
    if invoice.igst_total and (invoice.cgst_total or invoice.sgst_total):
        reason = "The invoice charges IGST together with CGST or SGST. It should be one or the other."
        problems.append(Problem(reason, field="igst_total"))
    elif abs((invoice.cgst_total or ZERO) - (invoice.sgst_total or ZERO)) > facts.shop.invoice_tolerance:
        problems.append(Problem("CGST and SGST should be the same amount.", field="sgst_total"))
    if all(line.taxable_amount is not None and line.tax_rate is not None for line in invoice.lines):
        due = sum((line.taxable_amount * line.tax_rate for line in invoice.lines), ZERO) / HUNDRED
        due += (invoice.other_charges or ZERO) * (invoice.other_charges_tax_rate or ZERO) / HUNDRED
        difference = total_tax(invoice) - due
        if abs(difference) > facts.shop.invoice_tolerance:
            reason = f"Tax at the printed rates is {rupees(due)}, but the invoice charges {rupees(total_tax(invoice))}."
            field_name = "igst_total" if invoice.igst_total else "cgst_total"
            problems.append(Problem(reason, difference.quantize(PAISE), field=field_name))
    return problems


def check_total(facts: Facts) -> list[Problem]:
    invoice, limit, problems = facts.invoice, facts.shop.invoice_tolerance, []
    if any(line.taxable_amount is None for line in invoice.lines):
        return problems  # the required fields check reports this
    lines = sum((line.taxable_amount for line in invoice.lines), ZERO)
    if invoice.taxable_total is not None and abs(invoice.taxable_total - lines) > limit:
        reason = f"The lines add up to {rupees(lines)}, but the total before tax says {rupees(invoice.taxable_total)}."
        problems.append(Problem(reason, invoice.taxable_total - lines, field="taxable_total"))
    round_off = invoice.round_off or ZERO
    if abs(round_off) > limit:
        problems.append(Problem(f"Round-off is {rupees(round_off)}, which is more than rounding.", round_off,
                                field="round_off"))  # fmt: skip
    due = lines + (invoice.other_charges or ZERO) + total_tax(invoice) + round_off
    if invoice.grand_total is not None and abs(invoice.grand_total - due) > limit:
        reason = f"Lines, charges, tax and round-off add up to {rupees(due)}, but the total says "
        reason += f"{rupees(invoice.grand_total)}."
        problems.append(Problem(reason, invoice.grand_total - due, field="grand_total"))
    return problems


REQUIRED_HEADER = {
    "invoice_number": "invoice number",
    "invoice_date": "invoice date",
    "supplier_gstin": "supplier's GSTIN",
    "grand_total": "total",
}
REQUIRED_LINE = {
    "quantity": "quantity",
    "unit": "unit",
    "unit_price": "price",
    "taxable_amount": "amount before tax",
    "tax_rate": "tax rate",
}


def check_required_fields(facts: Facts) -> list[Problem]:
    invoice = facts.invoice
    problems = [
        Problem(f"The {label} is missing or can't be read.", field=name)
        for name, label in REQUIRED_HEADER.items()
        if getattr(invoice, name) is None
    ]
    if invoice.invoice_number and not make_key(invoice.invoice_number):
        problems.append(Problem("The invoice number has no letters or digits.", field="invoice_number"))
    for name, owner in (("supplier_gstin", "supplier's"), ("buyer_gstin", "shop's")):
        gstin = getattr(invoice, name)
        if gstin and gstin_problem(gstin):
            problems.append(Problem(f"The {owner} GSTIN {gstin} {gstin_problem(gstin)}.", field=name))
    if not invoice.lines:
        problems.append(Problem("The invoice has no items.", field="lines"))
    for line in invoice.lines:
        for name, label in REQUIRED_LINE.items():
            if getattr(line, name) is None:
                problems.append(Problem(f"The {label} is missing or can't be read.", None, line.line_number, name))
        if line.quantity is not None and line.quantity <= 0:
            problems.append(Problem("The quantity must be more than zero.", None, line.line_number, "quantity"))
        if not (line.description or line.item_code):
            problems.append(Problem("The item has no name or code.", None, line.line_number, "description"))
    return problems


# The name, the function, and what to say when it passes.
CHECKS: list[tuple[str, Callable[[Facts], list[Problem] | None], str]] = [
    ("duplicate", check_duplicate, "Not received before."),
    ("order_found", check_order_found, "The order exists and is open."),
    ("supplier", check_supplier, "The supplier is the one on the order."),
    ("item", check_item, "Every item is on the order."),
    ("unit", check_unit, "Units match the order."),
    ("quantity", check_quantity, "No more was billed than ordered."),
    ("price", check_price, "Prices match the order."),
    ("line_sum", check_line_sum, "Each line is worked out correctly."),
    ("tax", check_tax, "Tax matches the printed rates and the order."),
    ("total", check_total, "The total adds up."),
    ("required_fields", check_required_fields, "Nothing is missing."),
]


def run_checks(facts: Facts) -> list[CheckResult]:
    """Run every check. A check that can't be done gives no result, so the invoice can't be cleared."""
    results = []
    for name, check, success in CHECKS:
        problems = check(facts)
        if problems is None:
            continue
        if not problems:
            results.append(CheckResult(name, True, success))
        results += [CheckResult(name, False, p.reason, p.amount, p.line, p.field) for p in problems]
    return results


def all_passed(results: list[CheckResult]) -> bool:
    return {result.check_name for result in results if result.passed} == {name for name, _, _ in CHECKS}
