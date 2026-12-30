"""Each check: a pass, a failure, and the exact edge of its tolerance."""

from datetime import date
from decimal import Decimal

import pytest
from tests.helpers import make_facts

from invoice_checker import checks
from invoice_checker.checks import AcceptedLine
from invoice_checker.orders import OrderLine


def failed(facts) -> set[str]:
    return {result.check_name for result in checks.run_checks(facts) if not result.passed}


def only_problem(check, facts):
    problems = check(facts)
    assert len(problems) == 1
    return problems[0]


def test_a_correct_invoice_passes_all_eleven():
    results = checks.run_checks(make_facts())
    assert len(results) == 11
    assert checks.all_passed(results)


# (values changed on line 1, values changed on the header, the checks that must fail)
@pytest.mark.parametrize(
    ("line", "header", "expected"),
    [
        # Line sum: ₹0.05 is allowed.
        ({"taxable_amount": "480.05"}, {}, set()),
        ({"taxable_amount": "480.06"}, {}, {"line_sum"}),
        ({"taxable_amount": "479.95"}, {}, set()),
        ({"taxable_amount": "479.94"}, {}, {"line_sum"}),
        # Price: a difference of up to ₹0.05 on the line is allowed. 10 pieces at 0.005 more is ₹0.05.
        ({"unit_price": "48.005", "taxable_amount": "480.05"}, {}, set()),
        ({"unit_price": "48.006", "taxable_amount": "480.06"}, {}, {"price"}),
        ({"unit_price": "47.995", "taxable_amount": "479.95"}, {}, set()),
        ({"unit_price": "47.994", "taxable_amount": "479.94"}, {}, {"price"}),
        # Tax: ₹1.00 is allowed on the whole invoice. The right tax is 42.00.
        ({}, {"cgst_total": "21.50", "sgst_total": "21.50", "grand_total": "883.00"}, set()),
        ({}, {"cgst_total": "21.51", "sgst_total": "21.50", "grand_total": "883.01"}, {"tax"}),
        ({}, {"cgst_total": "20.50", "sgst_total": "20.50", "grand_total": "881.00"}, set()),
        ({}, {"cgst_total": "20.50", "sgst_total": "20.49", "grand_total": "880.99"}, {"tax"}),
        # Total: ₹1.00 is allowed.
        ({}, {"grand_total": "883.00"}, set()),
        ({}, {"grand_total": "883.01"}, {"total"}),
        ({}, {"grand_total": "881.00"}, set()),
        ({}, {"grand_total": "880.99"}, {"total"}),
        ({}, {"taxable_total": "841.00"}, set()),
        ({}, {"taxable_total": "841.01"}, {"total"}),
        ({}, {"round_off": "1.00", "grand_total": "883.00"}, set()),
        ({}, {"round_off": "1.01", "grand_total": "883.01"}, {"total"}),
        # Quantity: no tolerance.
        ({"quantity": "10.001", "taxable_amount": "480.05"}, {}, {"quantity"}),
        ({"quantity": "9", "taxable_amount": "432.00"},
         {"taxable_total": "792.00", "cgst_total": "19.80", "sgst_total": "19.80", "grand_total": "831.60"}, set()),
        # Required fields.
        ({}, {"invoice_number": None}, {"required_fields"}),
        ({}, {"invoice_number": "--"}, {"required_fields"}),
        ({}, {"invoice_date": "32/01/2026"}, {"required_fields"}),
        ({}, {"supplier_gstin": None}, {"required_fields"}),
        ({}, {"supplier_gstin": "29XQVZF3105K1ZD"}, {"required_fields", "supplier"}),
        ({}, {"buyer_gstin": "29XQVZF3105K1ZD"}, {"required_fields"}),
        ({"tax_rate": None}, {}, {"required_fields"}),
        ({"unit": None}, {}, {"required_fields"}),
        ({"unit": "Nos"}, {}, set()),
        # Tax rate and type.
        ({"tax_rate": "18%"}, {"cgst_total": "52.20", "sgst_total": "52.20", "grand_total": "944.40"}, {"tax"}),
        ({}, {"sgst_total": None, "igst_total": "21.00"}, {"tax"}),
        ({}, {"cgst_total": None, "sgst_total": None, "igst_total": "42.00"}, set()),
        ({}, {"cgst_total": "42.00", "sgst_total": None}, {"tax"}),
        # Freight is part of the tax and the total.
        ({}, {"other_charges": "100.00", "other_charges_tax_rate": "18%", "cgst_total": "30.00",
              "sgst_total": "30.00", "grand_total": "1,000.00"}, set()),
    ],
)  # fmt: skip
def test_amounts_and_required_fields(line, header, expected):
    assert failed(make_facts(line, **header)) == expected


def test_an_overcharge_is_explained_in_rupees():
    problem = only_problem(checks.check_price, make_facts({"unit_price": "52.00", "taxable_amount": "520.00"}))
    assert problem.reason == "Billed ₹52.00 each, ordered at ₹48.00. Extra cost ₹40.00."
    assert (problem.amount, problem.line, problem.field) == (Decimal("40.00"), 1, "unit_price")


def test_a_lower_price_is_a_negative_amount():
    problem = only_problem(checks.check_price, make_facts({"unit_price": "47.00"}))
    assert problem.amount == Decimal("-10.00")
    assert "Saving ₹10.00" in problem.reason


def test_duplicate():
    facts = make_facts()
    assert checks.check_duplicate(facts) == []
    facts.duplicate_of = {"invoice_id": 7, "state": "cleared"}
    problem = only_problem(checks.check_duplicate, facts)
    assert "invoice #7" in problem.reason
    assert problem.amount == Decimal("882.00")


def test_order_missing_unknown_or_closed():
    facts = make_facts()
    assert checks.check_order_found(facts) == []
    facts.order.status = "closed"
    assert "closed" in only_problem(checks.check_order_found, facts).reason
    facts.order, facts.matches = None, {}
    assert "no order with the number PO-1" in only_problem(checks.check_order_found, facts).reason
    facts.invoice.order_number = None
    assert "doesn't show" in only_problem(checks.check_order_found, facts).reason


def test_without_an_order_some_checks_are_not_done_and_nothing_can_clear():
    facts = make_facts()
    facts.order, facts.matches = None, {}
    results = checks.run_checks(facts)
    names = {result.check_name for result in results}
    assert names.isdisjoint({"supplier", "item", "unit", "quantity", "price"})
    assert not checks.all_passed(results)
    assert not checks.all_passed([result for result in results if result.passed])


def test_supplier():
    facts = make_facts(supplier_gstin="29WXYZB7716R1Z5")
    assert failed(facts) == {"supplier"}


def test_unmatched_item_gets_a_suggestion_but_never_a_match():
    facts = make_facts({"item_code": None, "description": "Glucose biscuit 500 g"})
    del facts.matches[1]
    assert "It may be “Glucose biscuit 800 g”" in only_problem(checks.check_item, facts).reason
    facts.invoice.lines[0].description = "Zzz"
    assert "isn't on the order" in only_problem(checks.check_item, facts).reason


def pack_facts(**line):
    """Line 1 was ordered as 2 cases of 24 pieces at ₹1,152.00 a case, which is ₹48.00 a piece."""
    facts = make_facts(line)
    ordered = OrderLine("S1", "A1", "Biscuit", Decimal(2), "CASE", Decimal(1152), Decimal(5),
                        "CASE", "PCS", Decimal(24), line_id=1)  # fmt: skip
    facts.order.lines[0] = facts.matches[1] = ordered
    return facts


def test_units_are_converted_only_when_the_order_says_how():
    exact = pack_facts(quantity="48")
    assert checks.check_unit(exact) == checks.check_quantity(exact) == checks.check_price(exact) == []
    assert "1 too many" not in str(checks.check_quantity(pack_facts(quantity="48")))
    assert checks.check_quantity(pack_facts(quantity="49")) != []
    assert "₹48.00" in only_problem(checks.check_price, pack_facts(quantity="48", unit_price="50.00")).reason

    unknown = make_facts({"unit": "CASE"})
    assert "doesn't say how many" in only_problem(checks.check_unit, unknown).reason
    assert checks.check_quantity(unknown) == checks.check_price(unknown) == []  # never guessed


def test_quantity_adds_up_earlier_invoices_and_repeated_lines():
    facts = make_facts({"quantity": "6"})
    facts.accepted = [AcceptedLine(9, 1, Decimal(4), "PCS")]
    assert checks.check_quantity(facts) == []
    facts.accepted = [AcceptedLine(9, 1, Decimal(5), "Nos")]
    problem = only_problem(checks.check_quantity, facts)
    assert problem.reason == "Billed 6 PCS and 5 on earlier invoices, but 10 ordered. That is 1 too many."
    assert problem.amount == Decimal("48.00")
    facts.accepted = [AcceptedLine(9, 1, Decimal(1), "CASE")]
    assert "can't be converted" in only_problem(checks.check_quantity, facts).reason

    twice = make_facts({"quantity": "6"})
    twice.matches[2] = twice.matches[1]  # both lines bill the same item: 6 + 4 = 10
    twice.invoice.lines[1].unit = "PCS"
    assert checks.check_quantity(twice) == []
    twice.invoice.lines[1].quantity = Decimal(5)
    assert only_problem(checks.check_quantity, twice).line == 2


def test_thirds_of_a_case_add_up_exactly():
    facts = pack_facts(quantity="16")
    facts.accepted = [AcceptedLine(8, 1, Decimal(16), "PCS"), AcceptedLine(9, 1, Decimal(16), "PCS")]
    assert checks.check_quantity(facts) == []


def test_an_empty_form_fails_without_crashing():
    facts = make_facts()
    facts.invoice = type(facts.invoice)()
    facts.order, facts.matches, facts.supplier_known = None, {}, False
    assert {"required_fields", "order_found"} <= failed(facts)


def test_dates_are_typed():
    assert make_facts().invoice.invoice_date == date(2026, 11, 5)
