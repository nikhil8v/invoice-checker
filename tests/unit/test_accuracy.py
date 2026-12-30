from copy import deepcopy

from evals.accuracy import compare
from tests.helpers import make_raw


def test_format_differences_are_not_errors_but_wrong_values_are():
    truth = make_raw(grand_total="1,250.00", supplier_name="Chilli House")
    assert compare(truth, truth | {"grand_total": "₹1250.00"}).differences == []
    wrong = compare(truth, truth | {"grand_total": "1,260.00", "supplier_name": "Chili House", "round_off": "0.10"})
    assert wrong.header_count - wrong.header_right == 3


def test_missed_and_invented_lines_count_as_wrong():
    truth = make_raw()
    fewer, more = deepcopy(truth), deepcopy(truth)
    fewer["lines"].pop()
    more["lines"].append(more["lines"][0])
    assert (compare(truth, fewer).lines_right, compare(truth, fewer).line_count) == (1, 2)
    assert (compare(truth, more).lines_right, compare(truth, more).line_count) == (2, 3)
