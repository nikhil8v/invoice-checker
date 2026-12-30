import psycopg
import pytest

from invoice_checker import store


def add_event(db) -> None:
    db.execute("INSERT INTO audit_log (actor, action) VALUES ('Asha', 'imported orders')")
    db.commit()


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_log SET actor = 'Someone else'", "DELETE FROM audit_log", "TRUNCATE audit_log"],
)
def test_audit_log_refuses_changes(db, statement):
    add_event(db)
    with pytest.raises(psycopg.errors.RaiseException, match="only be added to"):
        db.execute(statement)
    db.rollback()
    assert db.execute("SELECT actor FROM audit_log").fetchall() == [{"actor": "Asha"}]


def test_schema_can_be_created_twice(db):
    add_event(db)
    store.create_schema(db)
    assert db.execute("SELECT count(*) AS n FROM audit_log").fetchone()["n"] == 1


def test_only_one_accepted_invoice_with_the_same_number(db):
    db.execute("INSERT INTO suppliers (name, gstin) VALUES ('Test', 'X')")
    insert = """INSERT INTO invoices
        (file_sha256, file_name, source_type, page_count, state, supplier_id, financial_year, invoice_key)
        VALUES (%s, 'a.pdf', 'image', 1, %s, 1, '2026-27', 'A1')"""
    db.execute(insert, ("one", "rejected"))
    db.execute(insert, ("two", "approved"))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(insert, ("three", "cleared"))
