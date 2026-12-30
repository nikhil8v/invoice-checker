"""All database access."""

import psycopg
from psycopg.rows import dict_row

from invoice_checker.settings import ROOT, database_url


def connect(url: str | None = None) -> psycopg.Connection:
    """Open a connection. Rows come back as dictionaries."""
    return psycopg.connect(url or database_url(), row_factory=dict_row, connect_timeout=5)


def create_schema(connection: psycopg.Connection) -> None:
    """Create any missing tables."""
    connection.execute((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
    connection.commit()
