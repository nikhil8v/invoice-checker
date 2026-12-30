from decimal import Decimal

import pytest
from tests.helpers import load_answers

from invoice_checker.export import safe_cell
from invoice_checker.normalise import as_text, normalise_invoice


@pytest.mark.parametrize("text", ["=1+1", "+1", "-1", "@SUM(A1)", " =1", "\t=1"])
def test_text_that_looks_like_a_formula_is_made_safe(text):
    assert safe_cell(text) == "'" + text


def test_other_cells_are_unchanged():
    for value in ["Tea - 500 g", "PO-1", None, Decimal("-0.26")]:
        assert safe_cell(value) == value


def test_the_review_form_keeps_every_value():
    """Saved values shown as text and read back are the same."""
    for answer in load_answers("dev") + load_answers("test"):
        invoice = normalise_invoice(answer["printed"])
        assert normalise_invoice(as_text(invoice)) == invoice
