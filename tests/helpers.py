"""Shared by the tests: the sample files and a simple correct invoice."""

import csv
import json
from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path

from invoice_checker import store, workflow
from invoice_checker.checks import Facts
from invoice_checker.normalise import normalise_invoice, simplify_name
from invoice_checker.orders import Order, OrderLine
from invoice_checker.settings import load_shop

SAMPLES = Path(__file__).resolve().parents[1] / "sample_data"
SHOP = load_shop()
SUPPLIER_GSTIN = "29XQVZF3105K1ZC"

# A correct bill: 10 × 48.00 and 4 × 100.00 less 10%, 5% tax.
GOOD_INVOICE = {
    "supplier_name": "Zentari Foods", "supplier_gstin": SUPPLIER_GSTIN, "buyer_gstin": None,
    "invoice_number": "Z/1", "invoice_date": "05/11/2026", "order_number": "PO-1", "taxable_total": "840.00",
    "cgst_total": "21.00", "sgst_total": "21.00", "igst_total": None, "other_charges": None,
    "other_charges_tax_rate": None, "round_off": None, "grand_total": "882.00",
    "lines": [
        {"item_code": "A1", "description": "Biscuit 800 g", "hsn": "1905", "quantity": "10", "unit": "PCS",
         "unit_price": "48.00", "discount": None, "taxable_amount": "480.00", "tax_rate": "5%"},
        {"item_code": "A2", "description": "Tea 500 g", "hsn": "0902", "quantity": "4", "unit": "PKT",
         "unit_price": "100.00", "discount": "10%", "taxable_amount": "360.00", "tax_rate": "5%"},
    ],
}  # fmt: skip


def good_order() -> Order:
    lines = [
        OrderLine("S1", "A1", "Glucose biscuit 800 g", Decimal(10), "PCS", Decimal("48.00"), Decimal(5), line_id=1),
        OrderLine("S2", "A2", "Strong tea 500 g", Decimal(4), "PKT", Decimal("100.00"), Decimal(5), line_id=2),
    ]
    return Order("PO-1", "Zentari Foods", SUPPLIER_GSTIN, date(2026, 11, 1), "open", lines, 1, 1)


def make_raw(line_1: dict | None = None, **header: str | None) -> dict:
    """The correct invoice's text with some values changed."""
    raw = deepcopy(GOOD_INVOICE) | header
    raw["lines"][0] |= line_1 or {}
    return raw


def make_facts(line_1: dict | None = None, **header: str | None) -> Facts:
    order = good_order()
    invoice = normalise_invoice(make_raw(line_1, **header))
    return Facts(invoice, SHOP, order, matches={1: order.lines[0], 2: order.lines[1]})


def load_answers(name: str) -> list[dict]:
    paths = sorted((SAMPLES / "answers" / name).glob("*.json"))
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def load_sample_orders(connection, name: str) -> None:
    """Import a set's orders and the item names a person is taken to have confirmed earlier."""
    path = SAMPLES / "orders" / f"{name}_orders.csv"
    workflow.import_orders(connection, path.read_bytes(), path.name, "Test", SHOP)
    with (SAMPLES / "orders" / f"{name}_confirmed_names.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            supplier_id = store.find_supplier(connection, row["supplier_gstin"])
            if supplier_id:
                store.save_alias(connection, supplier_id, simplify_name(row["supplier_text"]), row["item_code"], "Test")
    connection.commit()
