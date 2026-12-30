import pytest

from invoice_checker import store, workflow
from invoice_checker.workflow import ALLOWED_CHANGES, NotAllowed

STATES = list(ALLOWED_CHANGES)
REFUSED = [(old, new) for old in STATES for new in STATES if new not in ALLOWED_CHANGES[old]]


def add_invoice(db, state: str) -> dict:
    row = db.execute(
        """INSERT INTO invoices (file_sha256, file_name, source_type, page_count, state)
        VALUES (%s, 'a', 'image', 1, %s) RETURNING invoice_id""",
        (state, state),
    ).fetchone()
    return store.get_invoice(db, row["invoice_id"], lock=True)


def test_there_are_exactly_five_allowed_changes():
    assert sum(len(new) for new in ALLOWED_CHANGES.values()) == 5
    assert len(REFUSED) == 31


def test_every_other_change_is_refused(db):
    invoice = add_invoice(db, "uploaded")
    for old, new in REFUSED:
        invoice["state"] = old
        with pytest.raises(NotAllowed):
            workflow.change_state(db, invoice, new, "Test")
    assert store.get_invoice(db, invoice["invoice_id"])["state"] == "uploaded"


def test_allowed_changes_are_recorded(db):
    for old, options in ALLOWED_CHANGES.items():
        for new in options:
            invoice = add_invoice(db, old)
            workflow.change_state(db, invoice, new, "Asha", "why")
            assert store.get_invoice(db, invoice["invoice_id"])["state"] == new
            event = store.get_events(db, invoice["invoice_id"])[-1]
            assert (event["before"], event["after"], event["reason"]) == ({"state": old}, {"state": new}, "why")
            db.execute("UPDATE invoices SET file_sha256 = %s WHERE file_sha256 = %s", (f"{old}-{new}", old))
