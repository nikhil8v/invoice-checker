import copy

import pytest
from tests.helpers import SAMPLES, load_answers

from invoice_checker.pdf_text import contains, values_not_found, words

DIGITAL = [(name, a) for name in ("dev", "test") for a in load_answers(name) if a["kind"] == "digital_pdf"]


@pytest.mark.parametrize("name", ["dev", "test"])
def test_true_values_are_found_in_every_digital_sample(name):
    for set_name, answer in DIGITAL:
        if set_name == name:
            content = (SAMPLES / "invoices" / name / answer["file"]).read_bytes()
            assert values_not_found(answer["printed"], content) == [], answer["file"]


@pytest.mark.parametrize("field", ["item_code", "quantity", "unit_price", "taxable_amount", "tax_rate"])
def test_a_value_from_another_row_is_not_accepted(field):
    # Choose an invoice whose lines don't all share the same value.
    name, answer = next((n, a) for n, a in DIGITAL if len({line[field] for line in a["printed"]["lines"]}) > 1)
    content = (SAMPLES / "invoices" / name / answer["file"]).read_bytes()
    raw = copy.deepcopy(answer["printed"])
    other = next(line[field] for line in raw["lines"] if line[field] != raw["lines"][0][field])
    raw["lines"][0][field] = other
    assert "line 1" in values_not_found(raw, content)


def test_a_wrong_total_is_not_found():
    name, answer = DIGITAL[0]
    content = (SAMPLES / "invoices" / name / answer["file"]).read_bytes()
    assert values_not_found(answer["printed"] | {"grand_total": "9,99,999.00"}, content) == ["grand_total"]


def test_words():
    row = words("Total: Rs.1,23,456.00 GSTIN:29ABC (5%)")
    assert row == ["TOTAL", "1,23,456.00", "GSTIN", "29ABC", "5%"]
    assert contains(row, "₹ 1,23,456.00")
    assert not contains(row, "456.00")
    assert not contains(row, "")
