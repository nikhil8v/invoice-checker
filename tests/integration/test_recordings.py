"""Replay Gemini's saved readings of the 20 development invoices through the whole app.

This repeats the results in docs/evaluation.md without a key. It fails if the model, prompt or structure
changed after the readings were saved, so an old response is never used by mistake.
"""

from evals.accuracy import compare
from tests.helpers import SAMPLES, SHOP, load_answers, load_sample_orders

from invoice_checker import reader, store, worker, workflow


def test_saved_readings_match_the_documented_results(db, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    load_sample_orders(db, "dev")
    recorded = reader.RecordedReader(model="gemini-3.5-flash-lite")
    header, lines, routes = [0, 0], [0, 0], 0
    for answer in load_answers("dev"):
        content = (SAMPLES / "invoices" / "dev" / answer["file"]).read_bytes()
        read = reader.parse_output(recorded.read(content, "").raw_output)
        result = compare(answer["printed"], read)
        header = [header[0] + result.header_right, header[1] + result.header_count]
        lines = [lines[0] + result.lines_right, lines[1] + result.line_count]

        invoice_id, _ = workflow.receive_file(db, content, answer["file"], "Test")
        db.commit()
        worker.process_next(db, recorded, SHOP)
        failed = sorted({r.check_name for r in store.get_results(db, invoice_id, 1) if not r.passed})
        got = {"state": store.get_invoice(db, invoice_id)["state"], "failed_checks": failed}
        routes += got == {name: answer["expected"][name] for name in got}
    assert (header, lines, routes) == ([280, 280], [94, 94], 20)
