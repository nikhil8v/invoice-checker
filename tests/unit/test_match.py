from dataclasses import replace

from tests.helpers import good_order

from invoice_checker.match import match_line, suggest
from invoice_checker.normalise import Line

LINES = good_order().lines


def test_exact_code_then_confirmed_name():
    assert match_line(Line(1, item_code="a1"), LINES, {}) == (LINES[0], "code")
    aliases = {"GLUCO BISC 800GM": "S1"}
    assert match_line(Line(1, description="Gluco Bisc. 800GM"), LINES, aliases) == (LINES[0], "alias")
    assert match_line(Line(1, item_code="NEW", description="Gluco Bisc 800GM"), LINES, aliases)[1] == "alias"


def test_similar_wording_is_never_a_match():
    line = Line(1, description="Glucose biscuit 500 g")
    assert match_line(line, LINES, {}) is None
    assert suggest(line, LINES)[0].item_code == "S1"


def test_a_code_and_a_name_that_disagree_go_to_a_person():
    assert match_line(Line(1, item_code="A1", description="Tea"), LINES, {"TEA": "S2"}) is None


def test_a_code_used_twice_on_the_order_goes_to_a_person():
    assert match_line(Line(1, item_code="A1"), [LINES[0], replace(LINES[1], supplier_item_code="A1")], {}) is None


def test_nothing_to_match():
    assert match_line(Line(1), [replace(LINES[0], supplier_item_code=None)], {}) is None
    assert suggest(Line(1), LINES) == []
