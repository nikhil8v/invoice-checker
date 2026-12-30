"""What happens to an invoice: its states, when it is checked, and who may move it on.

Every function here runs in the caller's transaction, so its changes are all saved or none are.
"""

from dataclasses import asdict

import psycopg

from invoice_checker import store
from invoice_checker.checks import CheckResult, Facts, all_passed, run_checks
from invoice_checker.files import inspect_file, read_file, save_file
from invoice_checker.match import match_line
from invoice_checker.normalise import (
    Invoice,
    financial_year,
    make_key,
    normalise_invoice,
    simplify_name,
    unreadable_values,
)
from invoice_checker.orders import parse_orders
from invoice_checker.pdf_text import values_not_found
from invoice_checker.settings import Shop

APP = "Invoice checker"  # the name in the audit log when no person was involved

ALLOWED_CHANGES = {
    "uploaded": {"reading"},
    "reading": {"cleared", "needs_review"},
    "needs_review": {"approved", "rejected"},
    "cleared": set(),
    "approved": set(),
    "rejected": set(),
}


class NotAllowed(Exception):
    """The request can't be done. The message is shown to the user."""


class ChangedMeanwhile(NotAllowed):
    """Someone else changed the invoice, or an invoice it depends on, after it was opened."""


def change_state(
    connection: psycopg.Connection, invoice: dict, new_state: str, actor: str, reason: str | None = None
) -> None:
    """Move an invoice to a new state and record it. `invoice` must be a locked row."""
    if new_state not in ALLOWED_CHANGES[invoice["state"]]:
        raise NotAllowed(f"An invoice that is {invoice['state']} can't become {new_state}.")
    store.update_invoice(connection, invoice["invoice_id"], state=new_state)
    store.add_event(
        connection, actor, new_state, invoice["invoice_id"], {"state": invoice["state"]}, {"state": new_state}, reason
    )
    invoice["state"] = new_state


def recheck_waiting(connection: psycopg.Connection, shop: Shop, except_invoice: int | None = None) -> None:
    """Check waiting invoices again after a new order or a confirmed name, which may settle a problem."""
    for invoice in store.lock_waiting(connection, except_invoice):
        before = store.get_results(connection, invoice["invoice_id"], invoice["version"])
        if check_invoice(connection, invoice["invoice_id"], shop) != before:
            # A new version, so a reviewer who has the old one open must look again.
            store.save_results(connection, invoice["invoice_id"], invoice["version"], before)
            next_version(connection, invoice)
            check_invoice(connection, invoice["invoice_id"], shop)


def import_orders(
    connection: psycopg.Connection, content: bytes, file_name: str, actor: str, shop: Shop
) -> dict[str, int]:
    """Save every order in a CSV file, or none of them."""
    counts = {"added": 0, "updated": 0, "unchanged": 0}
    for order in parse_orders(content):
        counts[store.add_order(connection, order)] += 1
    store.add_event(connection, actor, "imported orders", after={"file": file_name, **counts})
    recheck_waiting(connection, shop)
    return counts


def receive_file(connection: psycopg.Connection, content: bytes, file_name: str, actor: str) -> tuple[int, bool]:
    """Save an uploaded invoice and queue it. Returns its id, and False if it was uploaded before."""
    info = inspect_file(content)
    save_file(content, info.sha256)
    invoice_id = store.add_invoice(connection, info, file_name)
    if invoice_id is None:
        return store.find_by_file(connection, info.sha256), False
    store.add_event(connection, actor, "uploaded", invoice_id, after={"file": file_name})
    return invoice_id, True


def check_invoice(connection: psycopg.Connection, invoice_id: int, shop: Shop) -> list[CheckResult]:
    """Match the invoice to its order, run every check, and save both for the current version."""
    row = store.get_invoice(connection, invoice_id)
    invoice = store.get_values(connection, invoice_id)
    order = store.find_order(connection, invoice.order_number)
    supplier_id = store.find_supplier(connection, invoice.supplier_gstin) or (order.supplier_id if order else None)
    year = financial_year(invoice.invoice_date) if invoice.invoice_date else None
    key = make_key(invoice.invoice_number) or None
    store.update_invoice(
        connection,
        invoice_id,
        supplier_id=supplier_id,
        order_id=order.order_id if order else None,
        financial_year=year,
        invoice_key=key,
    )
    matches = {}
    if order:
        aliases = store.get_aliases(connection, order.supplier_id)
        for line in invoice.lines:
            found = match_line(line, order.lines, aliases)
            if found:
                matches[line.line_number] = found
    store.save_matches(connection, invoice_id, matches)
    duplicate = store.find_duplicate(connection, invoice_id, supplier_id, year, key) if supplier_id else None
    results = run_checks(
        Facts(
            invoice=invoice,
            shop=shop,
            order=order,
            matches={number: order_line for number, (order_line, _) in matches.items()},
            accepted=store.get_accepted_lines(connection, order.order_id, invoice_id) if order else [],
            supplier_known=supplier_id is not None,
            duplicate_of=duplicate,
        )
    )
    store.save_results(connection, invoice_id, row["version"], results)
    return results


def start_reading(connection: psycopg.Connection, invoice_id: int) -> None:
    invoice = store.get_invoice(connection, invoice_id, lock=True)
    if invoice["state"] == "uploaded":  # already 'reading' if an earlier worker stopped halfway
        change_state(connection, invoice, "reading", APP)


def finish_reading(connection: psycopg.Connection, invoice_id: int, raw: dict, shop: Shop) -> str:
    """Save the model's values, check them, and clear the invoice or send it to a person."""
    invoice = store.get_invoice(connection, invoice_id, lock=True)
    if invoice["state"] != "reading":
        return invoice["state"]  # another worker already finished this one
    values = normalise_invoice(raw)
    unconfirmed = unreadable_values(raw, values)
    digital = invoice["source_type"] == "digital_pdf"
    if digital:
        unconfirmed += values_not_found(raw, read_file(invoice["file_sha256"]))
    store.save_values(connection, invoice_id, values)
    store.update_invoice(connection, invoice_id, unconfirmed=unconfirmed)
    store.lock_accepting(connection)
    results = check_invoice(connection, invoice_id, shop)
    clear = digital and not unconfirmed and all_passed(results)
    change_state(connection, invoice, "cleared" if clear else "needs_review", APP)
    return invoice["state"]


def fail_reading(connection: psycopg.Connection, invoice_id: int, reason: str, shop: Shop) -> None:
    """Send an invoice that couldn't be read to a person, with an empty form."""
    invoice = store.get_invoice(connection, invoice_id, lock=True)
    if invoice["state"] != "reading":
        return
    store.save_values(connection, invoice_id, Invoice())
    check_invoice(connection, invoice_id, shop)
    change_state(connection, invoice, "needs_review", APP, reason)


def open_for_change(connection: psycopg.Connection, invoice_id: int, version: int, actor: str) -> dict:
    """Lock an invoice for a reviewer, refusing if it has moved on since they opened it."""
    if not actor.strip():
        raise NotAllowed("Type your name first.")
    invoice = store.get_invoice(connection, invoice_id, lock=True)
    if invoice is None:
        raise NotAllowed("There is no such invoice.")
    if invoice["version"] != version:
        raise ChangedMeanwhile("Someone else changed this invoice after you opened it. Open it again.")
    if invoice["state"] != "needs_review":
        raise ChangedMeanwhile("This invoice isn't waiting for review any more. Open it again.")
    return invoice


def next_version(connection: psycopg.Connection, invoice: dict) -> None:
    invoice["version"] += 1
    store.update_invoice(connection, invoice["invoice_id"], version=invoice["version"])


def correct_values(
    connection: psycopg.Connection, invoice_id: int, version: int, raw: dict, actor: str, shop: Shop
) -> int:
    """Save a reviewer's corrections, record what changed, and run every check again."""
    invoice = open_for_change(connection, invoice_id, version, actor)
    values = normalise_invoice(raw)
    unreadable = unreadable_values(raw, values)
    if unreadable:
        names = ", ".join(name.replace("_", " ") for name in unreadable)
        raise NotAllowed(f"These values aren't a proper number or date: {names}.")
    before, after = asdict(store.get_values(connection, invoice_id)), asdict(values)
    changed = [name for name in after if after[name] != before[name]]
    if not changed:
        return version
    store.save_values(connection, invoice_id, values)
    next_version(connection, invoice)
    store.add_event(
        connection, actor, "corrected", invoice_id,
        {name: before[name] for name in changed}, {name: after[name] for name in changed},
    )  # fmt: skip
    check_invoice(connection, invoice_id, shop)
    return invoice["version"]


def confirm_item(
    connection: psycopg.Connection, invoice_id: int, version: int, line_number: int, item_code: str, actor: str,
    shop: Shop,
) -> int:  # fmt: skip
    """Remember that this supplier's wording means this item, and run every check again."""
    invoice = open_for_change(connection, invoice_id, version, actor)
    order = store.find_order(connection, invoice["order_number"])
    if not order or item_code not in {line.item_code for line in order.lines}:
        raise NotAllowed("Choose an item that is on this invoice's order.")
    lines = {line.line_number: line for line in store.get_values(connection, invoice_id).lines}
    text = simplify_name(lines[line_number].description) if line_number in lines else ""
    if not text:
        raise NotAllowed("Type the item's name before confirming what it is.")
    before = store.get_aliases(connection, order.supplier_id).get(text)
    store.save_alias(connection, order.supplier_id, text, item_code, actor.strip())
    next_version(connection, invoice)
    store.add_event(
        connection, actor, "confirmed item", invoice_id,
        {"name": text, "item_code": before}, {"name": text, "item_code": item_code},
    )  # fmt: skip
    check_invoice(connection, invoice_id, shop)
    recheck_waiting(connection, shop, except_invoice=invoice_id)
    return invoice["version"]


def failures(results: list[CheckResult]) -> set[tuple]:
    return {(result.check_name, result.line_number, result.reason) for result in results if not result.passed}


def decide(
    connection: psycopg.Connection, invoice_id: int, version: int, decision: str, reason: str, actor: str, shop: Shop
) -> str | None:
    """Approve or reject. Returns a message if new problems appeared and the invoice stays in review.

    The checks run again here, because another invoice may have been accepted since the reviewer looked.
    """
    if decision not in ("approved", "rejected"):
        raise NotAllowed("Choose approve or reject.")
    invoice = open_for_change(connection, invoice_id, version, actor)
    reason = reason.strip()
    if decision == "approved":
        store.lock_accepting(connection)
        seen = failures(store.get_results(connection, invoice_id, version))
        results = check_invoice(connection, invoice_id, shop)
        if failures(results) - seen:
            next_version(connection, invoice)
            check_invoice(connection, invoice_id, shop)  # save the new results under the new version
            return "Something changed since you opened this invoice, and there is a new problem. Look at it again."
        row = store.get_invoice(connection, invoice_id)
        if row["supplier_id"] and row["invoice_key"] and row["financial_year"]:
            other = store.find_duplicate(
                connection, invoice_id, row["supplier_id"], row["financial_year"], row["invoice_key"]
            )
            if other and other["state"] in store.ACCEPTED_STATES:
                raise NotAllowed(
                    f"This bill was already accepted as invoice #{other['invoice_id']}. Reject this copy, or "
                    "correct the invoice number if it was read wrongly."
                )
        if not all_passed(results) and not reason:
            raise NotAllowed("Some checks still show a problem. Write why you are approving it anyway.")
    elif not reason:
        raise NotAllowed("Write why you are rejecting it.")
    change_state(connection, invoice, decision, actor.strip(), reason or None)
    return None


def review_reasons(connection: psycopg.Connection, invoice: dict, results: list[CheckResult]) -> list[str]:
    """Why this invoice needs a person, in plain words."""
    reasons = []
    reading = store.last_reading(connection, invoice["invoice_id"])
    if reading and reading["error"] and invoice["version"] == 1:
        return [f"The invoice couldn't be read: {reading['error']}. Type the values in from the picture."]
    if invoice["source_type"] != "digital_pdf":
        reasons.append("This is a photo or scan, so compare each value with the picture.")
    if invoice["unconfirmed"] and invoice["version"] == 1:
        names = ", ".join(name.replace("_", " ") for name in invoice["unconfirmed"])
        reasons.append(f"These weren't found in the PDF's own text, so check them: {names}.")
    names = {
        line["line_number"]: line["description"] for line in store.get_line_rows(connection, invoice["invoice_id"])
    }
    problems = []
    for result in results:
        if not result.passed:
            name = names.get(result.line_number)
            # The item check already names the item in its reason.
            problems.append(f"{name}: {result.reason}" if name and result.check_name != "item" else result.reason)
    return problems + reasons
