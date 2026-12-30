"""All database access. No decisions are made here."""

from dataclasses import asdict, astuple, fields
from datetime import date
from decimal import Decimal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from invoice_checker.checks import AcceptedLine, CheckResult
from invoice_checker.files import FileInfo
from invoice_checker.normalise import HEADER_FIELDS, LINE_FIELDS, Invoice, Line, make_key
from invoice_checker.orders import Order, OrderLine
from invoice_checker.settings import ROOT, database_url

ACCEPTED_STATES = ["cleared", "approved"]
ORDER_LINE_FIELDS = [item.name for item in fields(OrderLine) if item.name != "line_id"]
RESULT_FIELDS = [item.name for item in fields(CheckResult)]


class OrderConflict(Exception):
    """An order in the file is different from the saved order with the same number."""


def connect(url: str | None = None) -> psycopg.Connection:
    """Open a connection. Rows come back as dictionaries."""
    return psycopg.connect(url or database_url(), row_factory=dict_row, connect_timeout=5)


def create_schema(connection: psycopg.Connection) -> None:
    """Create any missing tables. The lock stops two programs from doing it at the same moment."""
    connection.execute("SELECT pg_advisory_xact_lock(1)")
    connection.execute((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
    connection.commit()


def lock_accepting(connection: psycopg.Connection) -> None:
    """Let only one invoice at a time be checked and accepted, until this transaction ends.

    Without it, two invoices for one order could both pass the quantity check at the same moment.
    """
    connection.execute("SELECT pg_advisory_xact_lock(2)")


def insert_many(connection: psycopg.Connection, table: str, columns: list[str], rows: list[tuple]) -> None:
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join([sql.Placeholder()] * len(columns)),
    )
    # A plain loop. For a few rows it was measured to be much faster than executemany, which waited 40 ms a call.
    for row in rows:
        connection.execute(query, row)


def json_ready(value: object) -> object:
    """Turn decimals and dates into text, so the audit log keeps them exactly."""
    if isinstance(value, dict):
        return {key: json_ready(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_ready(item) for item in value]
    return str(value) if isinstance(value, Decimal | date) else value


def add_event(
    connection: psycopg.Connection,
    actor: str,
    action: str,
    invoice_id: int | None = None,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
) -> None:
    connection.execute(
        """INSERT INTO audit_log (invoice_id, actor, action, before, after, reason)
        VALUES (%s, %s, %s, %s, %s, %s)""",
        (
            invoice_id, actor, action,
            Jsonb(json_ready(before)) if before is not None else None,
            Jsonb(json_ready(after)) if after is not None else None,
            reason,
        ),
    )  # fmt: skip


# Orders


def add_order(connection: psycopg.Connection, order: Order) -> str:
    """Save one order. Returns 'added', 'updated' (only its status changed) or 'unchanged'."""
    saved = find_order(connection, order.order_number)
    if saved:

        def content(item: Order) -> tuple:
            lines = [tuple(getattr(line, name) for name in ORDER_LINE_FIELDS) for line in item.lines]
            return item.supplier_gstin, item.order_date, sorted(lines, key=lambda line: line[0])

        if content(saved) != content(order):
            raise OrderConflict(f"Order {order.order_number} was imported before with different details.")
        if saved.status == order.status:
            return "unchanged"
        connection.execute("UPDATE orders SET status = %s WHERE order_id = %s", (order.status, saved.order_id))
        return "updated"
    supplier_id = connection.execute(
        """INSERT INTO suppliers (name, gstin) VALUES (%s, %s)
        ON CONFLICT (gstin) DO UPDATE SET name = suppliers.name RETURNING supplier_id""",
        (order.supplier_name, order.supplier_gstin),
    ).fetchone()["supplier_id"]
    order_id = connection.execute(
        """INSERT INTO orders (order_number, supplier_id, order_date, status)
        VALUES (%s, %s, %s, %s) RETURNING order_id""",
        (order.order_number, supplier_id, order.order_date, order.status),
    ).fetchone()["order_id"]
    rows = [(order_id, *(getattr(line, name) for name in ORDER_LINE_FIELDS)) for line in order.lines]
    insert_many(connection, "order_lines", ["order_id", *ORDER_LINE_FIELDS], rows)
    return "added"


def find_order(connection: psycopg.Connection, order_number: str | None) -> Order | None:
    """Find an order by its number, ignoring case, spaces and punctuation."""
    key = make_key(order_number)
    if not key:
        return None
    rows = connection.execute(
        """SELECT o.*, s.name, s.gstin FROM orders o JOIN suppliers s USING (supplier_id)
        WHERE regexp_replace(upper(o.order_number), '[^A-Z0-9]', '', 'g') = %s""",
        (key,),
    ).fetchall()
    if len(rows) != 1:
        return None
    row = rows[0]
    lines = connection.execute(
        "SELECT * FROM order_lines WHERE order_id = %s ORDER BY line_id", (row["order_id"],)
    ).fetchall()
    return Order(
        row["order_number"], row["name"], row["gstin"], row["order_date"], row["status"],
        [OrderLine(**{name: line[name] for name in [*ORDER_LINE_FIELDS, "line_id"]}) for line in lines],
        row["order_id"], row["supplier_id"],
    )  # fmt: skip


def find_supplier(connection: psycopg.Connection, gstin: str | None) -> int | None:
    row = connection.execute("SELECT supplier_id FROM suppliers WHERE gstin = %s", (gstin,)).fetchone()
    return row["supplier_id"] if row else None


def get_aliases(connection: psycopg.Connection, supplier_id: int) -> dict[str, str]:
    rows = connection.execute(
        "SELECT supplier_text, item_code FROM item_aliases WHERE supplier_id = %s", (supplier_id,)
    ).fetchall()
    return {row["supplier_text"]: row["item_code"] for row in rows}


def save_alias(connection: psycopg.Connection, supplier_id: int, text: str, item_code: str, actor: str) -> None:
    """Remember a confirmed name. `text` must already be simplified."""
    connection.execute(
        """INSERT INTO item_aliases (supplier_id, supplier_text, item_code, confirmed_by)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (supplier_id, supplier_text) DO UPDATE
        SET item_code = excluded.item_code, confirmed_by = excluded.confirmed_by, confirmed_at = now()""",
        (supplier_id, text, item_code, actor),
    )


# Invoices


def add_invoice(connection: psycopg.Connection, info: FileInfo, file_name: str) -> int | None:
    """Create the invoice and its job. Returns None if this exact file was uploaded before."""
    row = connection.execute(
        """INSERT INTO invoices (file_sha256, file_name, source_type, page_count) VALUES (%s, %s, %s, %s)
        ON CONFLICT (file_sha256) DO NOTHING RETURNING invoice_id""",
        (info.sha256, file_name, info.source_type, info.page_count),
    ).fetchone()
    if not row:
        return None
    connection.execute("INSERT INTO jobs (invoice_id) VALUES (%s)", (row["invoice_id"],))
    return row["invoice_id"]


def find_by_file(connection: psycopg.Connection, sha256: str) -> int:
    row = connection.execute("SELECT invoice_id FROM invoices WHERE file_sha256 = %s", (sha256,)).fetchone()
    return row["invoice_id"]


def get_invoice(connection: psycopg.Connection, invoice_id: int, lock: bool = False) -> dict | None:
    """Return the invoice's row. With `lock`, nobody else can change it until this transaction ends."""
    query = "SELECT * FROM invoices WHERE invoice_id = %s"
    if lock:
        query += " FOR UPDATE"
    return connection.execute(query, (invoice_id,)).fetchone()


def lock_waiting(connection: psycopg.Connection, except_invoice: int | None) -> list[dict]:
    """Lock every invoice waiting for review, leaving out any that someone is changing right now."""
    return connection.execute(
        """SELECT * FROM invoices WHERE state = 'needs_review' AND invoice_id IS DISTINCT FROM %s
        ORDER BY invoice_id FOR UPDATE SKIP LOCKED""",
        (except_invoice,),
    ).fetchall()


def get_values(connection: psycopg.Connection, invoice_id: int) -> Invoice:
    """Return the invoice's current values, as the checks use them."""
    row = get_invoice(connection, invoice_id)
    lines = [Line(**{name: line[name] for name in LINE_FIELDS}) for line in get_line_rows(connection, invoice_id)]
    return Invoice(**{name: row[name] for name in HEADER_FIELDS}, lines=lines)


def get_line_rows(connection: psycopg.Connection, invoice_id: int) -> list[dict]:
    return connection.execute(
        "SELECT * FROM invoice_lines WHERE invoice_id = %s ORDER BY line_number", (invoice_id,)
    ).fetchall()


def update_invoice(connection: psycopg.Connection, invoice_id: int, **values: object) -> None:
    changes = sql.SQL(", ").join(sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in values)
    query = sql.SQL("UPDATE invoices SET {} WHERE invoice_id = {}").format(changes, sql.Placeholder("invoice_id"))
    connection.execute(query, {**values, "invoice_id": invoice_id})


def save_values(connection: psycopg.Connection, invoice_id: int, invoice: Invoice) -> None:
    """Replace the invoice's values and lines, so doing it twice changes nothing."""
    values = asdict(invoice)
    values.pop("lines")
    update_invoice(connection, invoice_id, **values)
    connection.execute("DELETE FROM invoice_lines WHERE invoice_id = %s", (invoice_id,))
    rows = [(invoice_id, *astuple(line)) for line in invoice.lines]
    insert_many(connection, "invoice_lines", ["invoice_id", *LINE_FIELDS], rows)


def save_matches(connection: psycopg.Connection, invoice_id: int, matches: dict[int, tuple[OrderLine, str]]) -> None:
    connection.execute(
        "UPDATE invoice_lines SET order_line_id = NULL, match_method = NULL WHERE invoice_id = %s", (invoice_id,)
    )
    for line_number, (order_line, method) in matches.items():
        connection.execute(
            """UPDATE invoice_lines SET order_line_id = %s, match_method = %s
            WHERE invoice_id = %s AND line_number = %s""",
            (order_line.line_id, method, invoice_id, line_number),
        )


def find_duplicate(
    connection: psycopg.Connection, invoice_id: int, supplier_id: int, year: str, key: str
) -> dict | None:
    """Another invoice with this number: an accepted one, or an earlier one that wasn't rejected."""
    return connection.execute(
        """SELECT invoice_id, state FROM invoices
        WHERE supplier_id = %s AND financial_year = %s AND invoice_key = %s AND invoice_id <> %s
          AND (state = ANY(%s) OR (invoice_id < %s AND state <> 'rejected'))
        ORDER BY state = ANY(%s) DESC, invoice_id LIMIT 1""",
        (supplier_id, year, key, invoice_id, ACCEPTED_STATES, invoice_id, ACCEPTED_STATES),
    ).fetchone()


def get_accepted_lines(connection: psycopg.Connection, order_id: int, except_invoice: int) -> list[AcceptedLine]:
    """Lines already billed for this order on approved and cleared invoices."""
    rows = connection.execute(
        """SELECT l.invoice_id, l.order_line_id, l.quantity, l.unit
        FROM invoice_lines l JOIN invoices i USING (invoice_id)
        WHERE i.order_id = %s AND i.invoice_id <> %s AND i.state = ANY(%s) AND l.order_line_id IS NOT NULL""",
        (order_id, except_invoice, ACCEPTED_STATES),
    ).fetchall()
    return [AcceptedLine(**row) for row in rows]


def save_results(connection: psycopg.Connection, invoice_id: int, version: int, results: list[CheckResult]) -> None:
    connection.execute(
        "DELETE FROM check_results WHERE invoice_id = %s AND invoice_version = %s", (invoice_id, version)
    )
    rows = [(invoice_id, version, *astuple(result)) for result in results]
    insert_many(connection, "check_results", ["invoice_id", "invoice_version", *RESULT_FIELDS], rows)


def get_results(connection: psycopg.Connection, invoice_id: int, version: int) -> list[CheckResult]:
    rows = connection.execute(
        "SELECT * FROM check_results WHERE invoice_id = %s AND invoice_version = %s ORDER BY result_id",
        (invoice_id, version),
    ).fetchall()
    return [CheckResult(**{name: row[name] for name in RESULT_FIELDS}) for row in rows]


# Jobs and readings


def claim_job(connection: psycopg.Connection, lock_seconds: int, invoice_id: int | None = None) -> dict | None:
    """Take the next job that is due, or whose worker stopped before finishing.

    SKIP LOCKED makes two workers take different jobs instead of waiting for each other.
    """
    return connection.execute(
        """UPDATE jobs SET status = 'running', attempts = attempts + 1,
            locked_until = now() + make_interval(secs => %(seconds)s)
        WHERE job_id = (
            SELECT job_id FROM jobs
            WHERE ((status = 'waiting' AND run_after <= now()) OR (status = 'running' AND locked_until < now()))
              AND (%(invoice_id)s::bigint IS NULL OR invoice_id = %(invoice_id)s)
            ORDER BY run_after, job_id LIMIT 1 FOR UPDATE SKIP LOCKED
        ) RETURNING *""",
        {"seconds": lock_seconds, "invoice_id": invoice_id},
    ).fetchone()


def finish_job(connection: psycopg.Connection, job: dict, status: str) -> None:
    """Close a job. The attempt number stops a slow worker from closing a job someone else has taken over."""
    connection.execute(
        "UPDATE jobs SET status = %s, locked_until = NULL WHERE job_id = %s AND attempts = %s",
        (status, job["job_id"], job["attempts"]),
    )


def retry_job(connection: psycopg.Connection, job: dict, seconds: float) -> None:
    connection.execute(
        """UPDATE jobs SET status = 'waiting', locked_until = NULL, run_after = now() + make_interval(secs => %s)
        WHERE job_id = %s AND attempts = %s""",
        (seconds, job["job_id"], job["attempts"]),
    )


def add_reading(connection: psycopg.Connection, invoice_id: int, **values: object) -> None:
    insert_many(connection, "readings", ["invoice_id", *values], [(invoice_id, *values.values())])


def count_invalid_readings(connection: psycopg.Connection, invoice_id: int) -> int:
    """Readings where the model answered, but not in the agreed structure."""
    return connection.execute(
        "SELECT count(*) AS n FROM readings WHERE invoice_id = %s AND error IS NOT NULL AND raw_output IS NOT NULL",
        (invoice_id,),
    ).fetchone()["n"]


# Lists for the app


def list_invoices(connection: psycopg.Connection, states: list[str] | None = None, search: str = "") -> list[dict]:
    """Invoices, newest first. The search looks in the number, supplier, order and file name."""
    return connection.execute(
        """SELECT i.*, j.status AS job_status, j.attempts, j.run_after
        FROM invoices i JOIN jobs j USING (invoice_id)
        WHERE (%(states)s::text[] IS NULL OR i.state = ANY(%(states)s))
          AND (%(search)s = '' OR strpos(lower(concat_ws(' ', i.invoice_number, i.supplier_name, i.order_number,
                                                          i.file_name)), lower(%(search)s)) > 0)
        ORDER BY i.invoice_id DESC LIMIT 500""",
        {"states": states, "search": search.strip()},
    ).fetchall()


def list_accepted(connection: psycopg.Connection) -> list[dict]:
    return connection.execute(
        "SELECT * FROM invoices WHERE state = ANY(%s) ORDER BY invoice_id", (ACCEPTED_STATES,)
    ).fetchall()


def get_events(connection: psycopg.Connection, invoice_id: int) -> list[dict]:
    return connection.execute(
        "SELECT * FROM audit_log WHERE invoice_id = %s ORDER BY event_id", (invoice_id,)
    ).fetchall()


def last_reading(connection: psycopg.Connection, invoice_id: int) -> dict | None:
    return connection.execute(
        "SELECT * FROM readings WHERE invoice_id = %s ORDER BY reading_id DESC LIMIT 1", (invoice_id,)
    ).fetchone()
