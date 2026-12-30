"""Match invoice lines to order lines.

Only an exact supplier item code or a name confirmed by a person counts as a match. Similar wording is
used to suggest a match to a person, because '500 g' and '800 g' look almost the same to it.
"""

from difflib import SequenceMatcher

from invoice_checker.normalise import Line, simplify_name
from invoice_checker.orders import OrderLine

SUGGEST_ABOVE = 0.6  # only decides what a person is shown, never what is accepted


def match_line(line: Line, order_lines: list[OrderLine], aliases: dict[str, str]) -> tuple[OrderLine, str] | None:
    """Return the order line and how it was matched ('code' or 'alias'), or None."""
    code = (line.item_code or "").upper()
    by_code = [item for item in order_lines if code and (item.supplier_item_code or "").upper() == code]
    confirmed_item = aliases.get(simplify_name(line.description))
    by_alias = [item for item in order_lines if item.item_code == confirmed_item]
    if len(by_code) > 1 or (by_code and by_alias and by_code != by_alias):
        return None  # the code and the name disagree, so a person must look
    if by_code:
        return by_code[0], "code"
    if by_alias:
        return by_alias[0], "alias"
    return None


def suggest(line: Line, order_lines: list[OrderLine]) -> list[OrderLine]:
    """Order lines with similar wording, most similar first."""
    name = simplify_name(line.description)
    if not name:
        return []

    def similarity(item: OrderLine) -> float:
        return SequenceMatcher(None, name, simplify_name(item.description)).ratio()

    return [item for item in sorted(order_lines, key=similarity, reverse=True) if similarity(item) > SUGGEST_ABOVE]
