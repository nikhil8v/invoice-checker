from decimal import Decimal

from invoice_checker.settings import load_shop


def test_tolerances_are_exact_decimals():
    shop = load_shop()
    assert shop.line_tolerance == Decimal("0.05")
    assert shop.invoice_tolerance == Decimal("1.00")
