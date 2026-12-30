"""The web service with a real database: uploads, reviews, two people at once, and the export."""

import csv
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from tests.helpers import SAMPLES, SHOP, load_answers, load_sample_orders

from invoice_checker import store, workflow

ANSWERS = load_answers("dev")


def find(mistake: str | None, kind: str = "digital_pdf", oddity: str | None = None) -> dict:
    return next(
        a
        for a in ANSWERS
        if (a["mistake"] or {}).get("what") == mistake and a["kind"] == kind and a["oddity"] == oddity
    )


@pytest.fixture
def api(db, database_url, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", database_url)
    load_sample_orders(db, "dev")
    from invoice_checker.api import app

    with TestClient(app, base_url="http://localhost", headers={"X-Reviewer": "Asha"}) as client:
        yield client


def upload(api, answer: dict, extra: bytes = b"") -> int:
    content = (SAMPLES / "invoices" / "dev" / answer["file"]).read_bytes() + extra
    response = api.post("/invoices", files={"file": (answer["file"], content)})
    assert response.status_code == 200, response.text
    return response.json()["invoice_id"]


def read(db, invoice_id: int, values: dict) -> str:
    workflow.start_reading(db, invoice_id)
    state = workflow.finish_reading(db, invoice_id, values, SHOP)
    db.commit()
    return state


def add(api, db, answer: dict, extra: bytes = b"", **changes) -> int:
    invoice_id = upload(api, answer, extra)
    read(db, invoice_id, answer["printed"] | changes)
    return invoice_id


def get(api, invoice_id: int) -> dict:
    return api.get(f"/invoices/{invoice_id}").json()


def decide(api, invoice_id: int, decision="approved", reason="", version=1, name="Asha"):
    body = {"version": version, "decision": decision, "reason": reason}
    return api.post(f"/invoices/{invoice_id}/decision", json=body, headers={"X-Reviewer": name})


def test_queue_puts_the_largest_money_difference_first(api, db):
    add(api, db, find(None, "image"))
    add(api, db, find("price above"))
    add(api, db, find("wrong total"))
    amounts = [abs(float(invoice["amount_difference"])) for invoice in api.get("/queue").json()]
    assert amounts == sorted(amounts, reverse=True)
    assert amounts[0] > amounts[-1] == 0
    assert "photo" in api.get("/queue").json()[-1]["reasons"][0]


def test_approving_a_problem_needs_a_reason_and_rejecting_always_does(api, db):
    invoice_id = add(api, db, find("price above"))
    assert decide(api, invoice_id).status_code == 400
    assert decide(api, invoice_id, "rejected").status_code == 400
    assert decide(api, invoice_id, "cleared", "x").status_code == 400
    assert decide(api, invoice_id, reason="Agreed by phone").status_code == 200
    event = get(api, invoice_id)["events"][-1]
    assert (event["actor"], event["action"], event["reason"]) == ("Asha", "approved", "Agreed by phone")


def test_a_correct_photo_can_be_approved_without_a_reason(api, db):
    invoice_id = add(api, db, find(None, "image"))
    assert decide(api, invoice_id).status_code == 200


def test_a_correction_runs_the_checks_again_and_keeps_the_original_reading(api, db):
    answer = find(None, "image")
    invoice_id = upload(api, answer)
    misread = answer["printed"] | {"grand_total": "1.00"}
    store.add_reading(db, invoice_id, raw_output=json.dumps(misread), model="m", prompt_version="p", recorded=True)
    read(db, invoice_id, misread)
    assert not all(result["passed"] for result in get(api, invoice_id)["results"])

    values = get(api, invoice_id)["values"] | {"grand_total": answer["printed"]["grand_total"]}
    response = api.put(f"/invoices/{invoice_id}/values", json={"version": 1, "values": values})
    assert response.json() == {"version": 2}
    after = get(api, invoice_id)
    assert all(result["passed"] for result in after["results"])
    event = after["events"][-1]
    assert event["action"] == "corrected"
    assert event["before"] == {"grand_total": "1.00"}
    assert db.execute("SELECT raw_output FROM readings").fetchone()["raw_output"] == json.dumps(misread)


def test_saving_without_a_change_does_nothing(api, db):
    invoice_id = add(api, db, find("price above"))
    body = {"version": 1, "values": get(api, invoice_id)["values"]}
    assert api.put(f"/invoices/{invoice_id}/values", json=body).json() == {"version": 1}


def test_a_value_that_is_not_a_number_is_refused(api, db):
    invoice_id = add(api, db, find("price above"))
    values = get(api, invoice_id)["values"] | {"grand_total": "about 500"}
    response = api.put(f"/invoices/{invoice_id}/values", json={"version": 1, "values": values})
    assert response.status_code == 400
    assert "grand total" in response.json()["detail"][0]


def test_the_second_of_two_reviewers_is_refused(api, db):
    invoice_id = add(api, db, find("price above"))
    values = get(api, invoice_id)["values"]
    first = api.put(f"/invoices/{invoice_id}/values", json={"version": 1, "values": values | {"supplier_name": "A"}})
    second = api.put(f"/invoices/{invoice_id}/values", json={"version": 1, "values": values | {"supplier_name": "B"}})
    assert (first.status_code, second.status_code) == (200, 409)
    assert "Someone else changed" in second.json()["detail"][0]
    assert get(api, invoice_id)["values"]["supplier_name"] == "A"
    assert decide(api, invoice_id, reason="ok", version=1).status_code == 409


def test_a_finished_invoice_cannot_be_changed(api, db):
    invoice_id = add(api, db, find("price above"))
    decide(api, invoice_id, "rejected", "Too expensive")
    assert decide(api, invoice_id, reason="Changed my mind").status_code == 409
    cleared = add(api, db, find(None))
    assert decide(api, cleared, "rejected", "x").status_code == 409


def approve_together(api, ids: list[int]) -> list[int]:
    """Approve several invoices at the same moment. Returns the sorted status codes."""
    barrier = threading.Barrier(len(ids))

    def approve(invoice_id: int) -> int:
        barrier.wait()
        return decide(api, invoice_id).status_code

    with ThreadPoolExecutor(len(ids)) as pool:
        return sorted(pool.map(approve, ids))


def test_two_invoices_approved_together_cannot_both_use_up_the_order(api, db):
    # Two different photos of full deliveries for one order, neither accepted yet, so both look fine.
    answer = find(None, "image")
    ids = [add(api, db, answer, extra=str(n).encode(), invoice_number=f"NEW/{n}") for n in range(2)]
    assert all(result["passed"] for i in ids for result in get(api, i)["results"])
    assert approve_together(api, ids) == [200, 409]
    states = sorted(get(api, i)["invoice"]["state"] for i in ids)
    assert states == ["approved", "needs_review"]
    waiting = next(get(api, i) for i in ids if get(api, i)["invoice"]["state"] == "needs_review")
    assert "too many" in " ".join(waiting["reasons"])
    assert waiting["invoice"]["version"] == 2


def test_the_same_invoice_approved_twice_at_once_is_recorded_once(api, db):
    invoice_id = add(api, db, find(None, "image"))
    assert approve_together(api, [invoice_id, invoice_id]) == [200, 409]
    assert [event["action"] for event in get(api, invoice_id)["events"]].count("approved") == 1


def test_a_bill_already_accepted_cannot_be_accepted_again_even_with_a_reason(api, db):
    first = add(api, db, find(None))
    copy = add(api, db, find(None), extra=b"\n% copy")
    assert get(api, first)["invoice"]["state"] == "cleared"
    assert get(api, copy)["invoice"]["state"] == "needs_review"
    response = decide(api, copy, reason="Pay it anyway")
    assert response.status_code == 400
    assert f"#{first}" in response.json()["detail"][0]
    assert decide(api, copy, "rejected", "Duplicate").status_code == 200


def test_a_confirmed_name_is_remembered_for_later_invoices(api, db):
    answer = find(None, "image", "unconfirmed wording")
    invoice_id = add(api, db, answer)
    waiting_too = add(api, db, answer, extra=b"2", invoice_number="NEW/2")
    data = get(api, invoice_id)
    item = next(item for item in data["items"] if not item["ordered"])
    assert decide(api, invoice_id).status_code == 400
    code = next(
        line["item_code"]
        for line in data["order"]["lines"]
        if line["item_code"] not in {i["ordered"]["item_code"] for i in data["items"] if i["ordered"]}
    )
    body = {"version": 1, "line_number": item["line_number"], "item_code": code}
    assert api.post(f"/invoices/{invoice_id}/items", json=body).json() == {"version": 2}
    assert all(result["passed"] for result in get(api, invoice_id)["results"])
    # The other waiting invoice was checked again too, under a new version.
    assert get(api, waiting_too)["invoice"]["version"] == 2
    assert all(result["passed"] for result in get(api, waiting_too)["results"])
    assert api.post(f"/invoices/{invoice_id}/items", json=body | {"version": 2, "item_code": "X"}).status_code == 400


def test_an_order_that_arrives_late_settles_a_waiting_invoice(api, db):
    path = SAMPLES / "orders" / "test_orders.csv"
    answer = next(a for a in load_answers("test") if a["kind"] == "image" and not a["mistake"] and not a["oddity"])
    content = (SAMPLES / "invoices" / "test" / answer["file"]).read_bytes()
    invoice_id = api.post("/invoices", files={"file": ("a.jpg", content)}).json()["invoice_id"]
    read(db, invoice_id, answer["printed"])
    assert "no order with the number" in " ".join(get(api, invoice_id)["reasons"])
    assert "item" in get(api, invoice_id)["not_checked"]
    assert api.post("/orders", files={"file": ("orders.csv", path.read_bytes())}).status_code == 200
    assert "no order with the number" not in " ".join(get(api, invoice_id)["reasons"])


def test_an_order_file_with_a_mistake_saves_nothing(api, db):
    lines = (SAMPLES / "orders" / "test_orders.csv").read_text(encoding="utf-8").splitlines()
    lines[5] = lines[5].replace(",open,", ",perhaps,")
    before = db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"]
    response = api.post("/orders", files={"file": ("orders.csv", "\n".join(lines).encode())})
    assert response.status_code == 422
    assert "Row 6" in response.json()["detail"][0]
    assert db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"] == before


def test_importing_orders_again(api, db):
    content = (SAMPLES / "orders" / "dev_orders.csv").read_bytes()
    counts = api.post("/orders", files={"file": ("o.csv", content)}).json()
    assert counts["added"] == counts["updated"] == 0 < counts["unchanged"]
    closed = api.post("/orders", files={"file": ("o.csv", content.replace(b",open,", b",closed,"))}).json()
    assert closed["updated"] == counts["unchanged"]
    assert api.post("/orders", files={"file": ("o.csv", content.replace(b",5,", b",18,"))}).status_code == 409


def test_uploads(api, db):
    answer = find(None)
    invoice_id = upload(api, answer)
    again = api.post("/invoices", files={"file": ("x.pdf", (SAMPLES / "invoices/dev" / answer["file"]).read_bytes())})
    assert again.json() == {"invoice_id": invoice_id, "new": False}
    assert api.post("/invoices", files={"file": ("x.pdf", b"not a pdf")}).status_code == 422
    assert api.get(f"/invoices/{invoice_id}/pages/1").content.startswith(b"\xff\xd8")
    assert api.get(f"/invoices/{invoice_id}/pages/2").status_code == 404
    assert api.get("/invoices/999").status_code == 404


def test_changes_need_a_name_and_a_local_address(api):
    without = {"X-Reviewer": "  "}
    assert api.post("/invoices", files={"file": ("x.pdf", b"x")}, headers=without).status_code == 400
    assert api.get("/invoices", headers={"Host": "evil.example"}).status_code == 400
    del api.headers["X-Reviewer"]
    assert api.post("/invoices", files={"file": ("x.pdf", b"x")}).status_code == 422


def test_search_and_export(api, db):
    accepted = add(api, db, find(None))
    formula = add(api, db, find(None, "image"), supplier_name='=HYPERLINK("http://x")')
    decide(api, formula)
    add(api, db, find("price above"))
    number = get(api, accepted)["invoice"]["invoice_number"]
    assert [row["invoice_id"] for row in api.get("/invoices", params={"search": number.lower()}).json()] == [accepted]
    assert len(api.get("/invoices", params={"state": "needs_review"}).json()) == 1

    rows = list(csv.DictReader(io.StringIO(api.get("/export.csv").content.decode("utf-8-sig"))))
    assert [row["state"] for row in rows] == ["cleared", "approved"]
    assert rows[1]["supplier_name"].startswith("'=")
    assert rows[0]["grand_total"] == get(api, accepted)["invoice"]["grand_total"]
