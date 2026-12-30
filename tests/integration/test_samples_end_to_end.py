"""All 80 invoices through the real database, given their true values and no model."""

import pytest
from tests.helpers import SAMPLES, SHOP, load_answers, load_sample_orders

from invoice_checker import store, workflow


@pytest.mark.parametrize("name", ["dev", "test"])
def test_every_sample_gets_its_expected_result(db, name, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    load_sample_orders(db, name)
    wrong = []
    for answer in load_answers(name):
        content = (SAMPLES / "invoices" / name / answer["file"]).read_bytes()
        invoice_id, _ = workflow.receive_file(db, content, answer["file"], "Test")
        workflow.start_reading(db, invoice_id)
        state = workflow.finish_reading(db, invoice_id, answer["printed"], SHOP)
        db.commit()
        failures = [result for result in store.get_results(db, invoice_id, 1) if not result.passed]
        got = (state, sorted({result.check_name for result in failures}))
        if got != (answer["expected"]["state"], answer["expected"]["failed_checks"]):
            wrong.append((answer["file"], answer["expected"], got, [result.reason for result in failures]))
        mistake = answer["mistake"]
        if mistake and mistake["amount_difference"]:
            amounts = [str(result.amount_difference) for result in failures]
            if amounts != [mistake["amount_difference"]]:
                wrong.append((answer["file"], mistake, amounts))
    assert wrong == []
