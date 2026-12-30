from datetime import date
from decimal import Decimal

import pytest
from tests.helpers import make_raw

from invoice_checker import normalise


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1,23,456.00", "123456.00"), ("₹ 52", "52"), ("Rs. 48/-", "48"), ("-0.26", "-0.26"), ("(0.26)", "-0.26"),
        ("(-) 0.26", "-0.26"), ("1234567.5", "1234567.5"), ("0", "0"),
        ("1.234,56", None), ("12,34", None), ("15,6?2", None), ("", None), (None, None), ("abc", None), ("NaN", None),
        ("1e5", None),
    ],
)  # fmt: skip
def test_amounts(text, value):
    assert normalise.parse_number(text) == (Decimal(value) if value else None)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("05/04/2026", date(2026, 4, 5)), ("18-Nov-2026", date(2026, 11, 18)), ("02.12.2026", date(2026, 12, 2)),
        ("27 March 2026", date(2026, 3, 27)), ("05-06-26", date(2026, 6, 5)), ("2026-04-05", date(2026, 4, 5)),
        ("04/25/2026", None), ("31/02/2026", None), ("soon", None), (None, None),
    ],
)  # fmt: skip
def test_dates_are_read_day_first(text, value):
    assert normalise.parse_date(text) == value


def test_financial_year_starts_in_april():
    assert normalise.financial_year(date(2026, 3, 31)) == "2025-26"
    assert normalise.financial_year(date(2026, 4, 1)) == "2026-27"
    assert normalise.financial_year(date(2099, 4, 1)) == "2099-00"


def test_discount_is_a_percent_or_an_amount():
    assert normalise.parse_discount("7.5%") == (Decimal("7.5"), None)
    assert normalise.parse_discount("120.00") == (None, Decimal("120.00"))
    assert normalise.parse_discount(None) == (None, None)


def test_invoice_numbers_ignore_case_spaces_and_punctuation():
    assert normalise.make_key("ZFD/26-27/0418") == normalise.make_key("zfd 26-27 - 0418")


def test_item_names_keep_word_breaks():
    assert normalise.simplify_name("Tea, 500 g.") == "TEA 500 G"
    assert normalise.simplify_name("Oil 1.5 L") != normalise.simplify_name("Oil 15 L")


def test_units_with_the_same_meaning_are_equal():
    assert normalise.simplify_unit("Nos.") == normalise.simplify_unit("pcs") == "PCS"
    assert normalise.simplify_unit("Case") != normalise.simplify_unit("pcs")
    assert normalise.simplify_unit("Crate") == "CRATE"


@pytest.mark.parametrize(
    ("gstin", "ok"),
    [
        ("27AAPFU0939F1ZV", True),  # a published example with a correct check digit
        ("27AAPFU0939F1ZW", False), ("27AAPFU0399F1ZV", False), ("27AAPFU0939F1Z", False), ("", False),
    ],
)  # fmt: skip
def test_gstin_format_and_check_digit(gstin, ok):
    assert (normalise.gstin_problem(gstin) is None) == ok


@pytest.mark.parametrize(
    ("amount", "text"),
    [("123456", "₹1,23,456.00"), ("999", "₹999.00"), ("-1000.5", "-₹1,000.50"), ("12345678.9", "₹1,23,45,678.90")],
)
def test_rupees_use_indian_commas(amount, text):
    assert normalise.rupees(Decimal(amount)) == text


def test_text_that_cannot_be_understood_is_named_and_not_guessed():
    raw = make_raw({"discount": "some", "quantity": "1O"}, grand_total="15,6?2", round_off="  ")
    invoice = normalise.normalise_invoice(raw)
    assert invoice.grand_total is None
    assert normalise.unreadable_values(raw, invoice) == ["grand_total", "line 1 quantity", "line 1 discount"]
