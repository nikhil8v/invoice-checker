"""Checks on the synthetic samples themselves. Nothing here uses the app's own checks."""

import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

SAMPLES = Path(__file__).resolve().parents[2] / "sample_data"
ALL_CHECKS = {
    "duplicate", "order_found", "supplier", "item", "unit", "quantity", "price", "line_sum", "tax", "total",
    "required_fields",
}  # fmt: skip


def load(name: str) -> list[dict]:
    return [
        json.loads(path.read_text(encoding="utf-8")) for path in sorted((SAMPLES / "answers" / name).glob("*.json"))
    ]


def number(text: str | None) -> Decimal:
    return Decimal(re.sub(r"[,%]", "", text or "0"))


@pytest.mark.parametrize(("name", "count"), [("dev", 20), ("test", 60)])
def test_every_answer_matches_an_invoice(name, count):
    answers = load(name)
    files = {path.name for path in (SAMPLES / "invoices" / name).iterdir()}
    assert len(answers) == count
    assert {answer["file"] for answer in answers} == files


def test_the_test_set_has_the_planned_mix():
    answers = load("test")
    assert Counter(answer["kind"] for answer in answers) == {"digital_pdf": 40, "image": 20}
    assert Counter(bool(answer["mistake"]) for answer in answers) == {True: 30, False: 30}


def test_every_check_has_at_least_two_planted_mistakes():
    planted = Counter(answer["mistake"]["check"] for answer in load("test") if answer["mistake"])
    assert set(planted) == ALL_CHECKS
    assert min(planted.values()) >= 2


def test_two_layouts_are_only_in_the_test_set():
    dev, test = ({answer["layout"] for answer in load(name)} for name in ("dev", "test"))
    assert len(dev | test) >= 6
    assert len(test - dev) == 2


@pytest.mark.parametrize("name", ["dev", "test"])
def test_every_printed_value_is_in_the_digital_pdf(name):
    for answer in load(name):
        if answer["kind"] != "digital_pdf":
            continue
        document = pdfium.PdfDocument(SAMPLES / "invoices" / name / answer["file"])
        text = " ".join(" ".join(page.get_textpage().get_text_range() for page in document).split())
        printed = answer["printed"]
        values = [value for key, value in printed.items() if key != "lines"]
        values += [value for line in printed["lines"] for value in line.values()]
        assert [value for value in values if value and value not in text] == [], answer["file"]


@pytest.mark.parametrize("name", ["dev", "test"])
def test_only_planted_mistakes_break_the_arithmetic(name):
    for answer in load(name):
        printed, wrong = answer["printed"], set()
        tax = Decimal(0)
        for line in printed["lines"]:
            due = number(line["quantity"]) * number(line["unit_price"]) * (100 - number(line["discount"])) / 100
            if abs(due - number(line["taxable_amount"])) > Decimal("0.05"):
                wrong.add("line_sum")
            tax += number(line["taxable_amount"]) * number(line["tax_rate"]) / 100
        tax += number(printed["other_charges"]) * number(printed["other_charges_tax_rate"]) / 100
        billed_tax = sum(number(printed[key]) for key in ("cgst_total", "sgst_total", "igst_total"))
        if abs(tax - billed_tax) > 1:
            wrong.add("tax")
        taxable = sum(number(line["taxable_amount"]) for line in printed["lines"])
        total = taxable + number(printed["other_charges"]) + billed_tax + number(printed["round_off"])
        if total != number(printed["grand_total"]) or taxable != number(printed["taxable_total"]):
            wrong.add("total")
        what = answer["mistake"]["what"] if answer["mistake"] else None
        planned = {"wrong line sum": {"line_sum"}, "wrong tax": {"tax"}, "wrong total": {"total"}}.get(what, set())
        assert wrong == planned, answer["file"]


def test_images_hold_no_location_or_camera_data():
    for path in SAMPLES.rglob("*.jpg"):
        with Image.open(path) as image:
            assert not image.getexif(), path.name


def test_the_generator_does_not_use_the_app():
    for path in (SAMPLES.parent / "tools").glob("*sample*.py"):
        assert "invoice_checker" not in path.read_text(encoding="utf-8"), path.name
