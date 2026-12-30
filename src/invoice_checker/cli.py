"""Commands for the terminal: check one file, or fill the demo."""

import argparse
import csv
import os
import sys
import tempfile
import time
from pathlib import Path

import psycopg

from invoice_checker import settings, store, workflow
from invoice_checker.files import FileRefused, real_type
from invoice_checker.normalise import simplify_name
from invoice_checker.reader import CannotRead, InvalidOutput, TemporaryError, make_reader, parse_output

SAMPLES = settings.ROOT / "sample_data"
DEMO_INVOICES = [
    ("dev/dev_04.pdf", "a correct invoice"),
    ("dev/dev_10.pdf", "a price higher than the order"),
    ("dev/dev_11.pdf", "the first bill again, with its number typed differently"),
    ("dev/dev_05.pdf", "an item that wasn't ordered"),
    ("dev/dev_14.pdf", "pieces billed for cases ordered"),
    ("dev/dev_06.pdf", "a wrong total"),
    ("dev/dev_13.jpg", "a photo"),
    ("demo/demo_01.jpg", "a failed reading"),
]


def connect_when_ready(seconds: int = 60) -> psycopg.Connection:
    """Connect, waiting for the database to start."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            connection = store.connect()
            store.create_schema(connection)
            return connection
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise SystemExit("The database isn't running. Start it with 'make demo' or 'make run'.") from None
            time.sleep(1)


def check_file(path: Path) -> int:
    """Read and check one invoice against the saved orders. Nothing is saved."""
    if not path.is_file():
        print(f"There is no file {path}")
        return 1
    shop, reader = settings.load_shop(), make_reader()
    if reader.recorded:
        print("Using saved readings. To read a new file, put a free Gemini key in .env.")
    with tempfile.TemporaryDirectory() as folder, connect_when_ready() as connection:
        os.environ["STORAGE_DIR"] = folder
        # A savepoint keeps every change inside one transaction, which is undone at the end.
        with connection.transaction(force_rollback=True):
            try:
                invoice_id, new = workflow.receive_file(connection, path.read_bytes(), path.name, "Terminal")
            except FileRefused as problem:
                print(problem)
                return 1
            if not new:
                print(f"This file is already in the app as invoice #{invoice_id}.")
                return 0
            try:
                content = path.read_bytes()
                values = parse_output(reader.read(content, real_type(content)).raw_output)
            except (CannotRead, InvalidOutput, TemporaryError) as problem:
                print(f"The invoice couldn't be read: {problem}.")
                return 1
            workflow.start_reading(connection, invoice_id)
            state = workflow.finish_reading(connection, invoice_id, values, shop)
            invoice = store.get_invoice(connection, invoice_id)
            results = store.get_results(connection, invoice_id, 1)
            print(f"\n{invoice['supplier_name']}, invoice {invoice['invoice_number']}, total {invoice['grand_total']}")
            for result in results:
                line = f" (line {result.line_number})" if result.line_number else ""
                print(f"  {'OK     ' if result.passed else 'PROBLEM'} {result.check_name}{line}: {result.reason}")
            if state == "cleared":
                print("Result: cleared. It matches its order. This does not mean paid.")
            else:
                print("Result: a person must look at it.")
                for reason in workflow.review_reasons(connection, invoice, results):
                    print(f"  - {reason}")
    return 0


def load_names(connection: psycopg.Connection, path: Path) -> None:
    """Load supplier wordings that a person is taken to have confirmed before the demo."""
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            supplier_id = store.find_supplier(connection, row["supplier_gstin"])
            if supplier_id:
                text = simplify_name(row["supplier_text"])
                store.save_alias(connection, supplier_id, text, row["item_code"], "Demo")


def fill_demo() -> int:
    """Add the sample orders and eight invoices, then wait until the worker has read them."""
    ids = {}
    with connect_when_ready() as connection:
        for name in ("dev", "demo"):
            path = SAMPLES / "orders" / f"{name}_orders.csv"
            workflow.import_orders(connection, path.read_bytes(), path.name, "Demo", settings.load_shop())
        load_names(connection, SAMPLES / "orders" / "dev_confirmed_names.csv")
        for file_name, meaning in DEMO_INVOICES:
            path = SAMPLES / "invoices" / file_name
            invoice_id, _ = workflow.receive_file(connection, path.read_bytes(), path.name, "Demo")
            ids[invoice_id] = meaning
        connection.commit()
        print("Reading 8 sample invoices from saved recordings...")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            rows = [store.get_invoice(connection, invoice_id) for invoice_id in ids]
            connection.commit()
            if all(row["state"] not in ("uploaded", "reading") for row in rows):
                break
            time.sleep(0.5)
        else:
            print("The worker hasn't finished. Look at its log with 'make logs'.")
            return 1
    for row in rows:
        print(f"  #{row['invoice_id']} {ids[row['invoice_id']]}: {row['state'].replace('_', ' ')}")
    print("\nOpen http://localhost:8501")
    return 0


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # so a Windows terminal can print ₹
    parser = argparse.ArgumentParser(prog="invoice-checker")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="read and check one invoice").add_argument("file", type=Path)
    commands.add_parser("demo", help="add the sample orders and invoices")
    commands.add_parser("need-key", help="stop with a message if there is no Gemini key")
    arguments = parser.parse_args()
    if arguments.command == "check":
        return check_file(arguments.file)
    if arguments.command == "demo":
        return fill_demo()
    if not os.getenv("GEMINI_API_KEY"):
        print("Live reading needs a free Gemini key. Copy .env.example to .env and add it, or run 'make demo'.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
