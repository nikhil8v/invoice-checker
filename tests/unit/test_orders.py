import pytest

from invoice_checker.orders import OrderFileError, parse_orders

HEADINGS = (
    "order_number,supplier_name,supplier_gstin,order_date,status,item_code,description,"
    "quantity,unit,unit_price,tax_rate,pack_unit,piece_unit,pack_size"
)
GOOD = "PO-1,Zentari,29XQVZF3105K1ZC,2026-11-01,open,S1,Tea,10,PCS,48.00,5,,,"


def problems(*rows: str, headings: str = HEADINGS) -> list[str]:
    with pytest.raises(OrderFileError) as error:
        parse_orders("\n".join([headings, *rows]).encode())
    return error.value.problems


def test_a_good_file():
    orders = parse_orders(("\ufeff" + "\n".join([HEADINGS, GOOD, GOOD.replace("S1", "S2")])).encode())
    assert len(orders) == 1
    assert [line.item_code for line in orders[0].lines] == ["S1", "S2"]


def test_every_problem_is_reported_with_its_row():
    found = problems(
        GOOD,
        GOOD.replace(",10,", ",ten,").replace("open", "maybe"),
        GOOD.replace("Tea", "").replace("S1", "S3"),
        GOOD,
    )
    assert found == [
        "Row 3: status 'maybe' must be open or closed",
        "Row 3: quantity 'ten' isn't a number",
        "Row 4: description is empty",
        "Row 5: item S1 is already on order PO-1",
    ]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (GOOD.replace(",10,", ",0,"), "more than zero"),
        (GOOD.replace("48.00", "-1"), "can't be negative"),
        (GOOD.replace("K1ZC", "K1ZD"), "wrong check digit"),
        (GOOD.replace("2026-11-01", "2026-13-01"), "isn't a date"),
        (GOOD[:-2] + "CASE,,", "must all be filled in"),
        (GOOD[:-2] + "CASE,PCS,0", "above zero"),
        (GOOD[:-2] + "CASE,BTL,24", "must be the same as"),
        (GOOD + ",extra", "more values"),
    ],
)
def test_bad_rows(row, message):
    assert message in problems(row)[0]


def test_bad_files():
    assert "missing column" in problems("a", headings="order_number")[0]
    assert "no orders" in problems()[0]
    with pytest.raises(OrderFileError, match="UTF-8"):
        parse_orders(b"\xff\xfe\x00bad")


def test_one_order_cannot_have_two_suppliers():
    other = GOOD.replace("29XQVZF3105K1ZC", "29WXYZB7716R1Z5").replace("S1", "S2")
    assert "different supplier" in problems(GOOD, other)[0]
