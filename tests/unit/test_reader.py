"""The Gemini reader against a pretend server on this computer, and the recorded reader."""

import http.server
import json
import threading
import time

import pytest
from tests.helpers import GOOD_INVOICE

from invoice_checker import reader
from invoice_checker.reader import (
    CannotRead,
    GeminiReader,
    InvalidOutput,
    OutdatedRecording,
    Pacer,
    RecordedReader,
    Response,
    TemporaryError,
)


@pytest.fixture
def server():
    """A server that gives one planned (status, headers, body, delay) and keeps the requests it got."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["content-length"])
            self.server.requests.append(json.loads(self.rfile.read(size)))
            status, headers, body, delay = self.server.plan
            if status is None:  # hang up without answering
                self.close_connection = True
                return
            time.sleep(delay)
            data = json.dumps(body).encode()
            try:
                self.send_response(status)
                for name, value in {"content-type": "application/json", "content-length": len(data), **headers}.items():
                    self.send_header(name, str(value))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the client stopped waiting

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests, server.plan = [], None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def call(server, status=200, headers=None, body=None, delay=0.0) -> Response:
    server.plan = (status, headers or {}, body or {}, delay)
    gemini = GeminiReader("not-a-real-key", "test-model", 6000, f"http://127.0.0.1:{server.server_port}")
    return gemini.read(b"%PDF-1.4 test", "application/pdf")


def test_one_request_that_google_is_asked_not_to_store(server):
    body = {
        "id": "x", "object": "interaction", "status": "completed",
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": "hello"}]}],
        "usage": {"total_input_tokens": 700, "total_output_tokens": 600, "total_thought_tokens": 50},
    }  # fmt: skip
    response = call(server, body=body)
    assert (response.raw_output, response.input_tokens, response.output_tokens) == ("hello", 700, 650)
    (request,) = server.requests
    assert request["store"] is False
    assert request["response_format"]["schema"] == reader.SCHEMA


def test_rate_limit_is_temporary_and_not_retried_by_the_library(server):
    with pytest.raises(TemporaryError) as error:
        call(server, 429, {"retry-after": "37"})
    assert error.value.wait_seconds == 37
    assert len(server.requests) == 1
    with pytest.raises(TemporaryError) as error:
        call(server, 429)
    assert error.value.wait_seconds == 60


def test_a_fault_at_google_is_temporary(server):
    with pytest.raises(TemporaryError, match="503"):
        call(server, 503)


def test_a_refused_request_is_final_and_hides_the_key(server):
    with pytest.raises(CannotRead) as error:
        call(server, 400, body={"error": {"message": "API key not-a-real-key is not valid"}})
    assert "not-a-real-key" not in str(error.value)


def test_a_slow_answer_times_out(server, monkeypatch):
    monkeypatch.setattr(reader, "TIMEOUT_SECONDS", 0.3)
    with pytest.raises(TemporaryError, match="didn't answer"):
        call(server, delay=1.0)


def test_a_lost_connection_is_temporary(server):
    with pytest.raises(TemporaryError, match="Couldn't reach"):
        call(server, status=None)


def test_calls_are_spaced_out():
    pacer = Pacer(per_minute=600)  # one every 0.1 s
    started = time.monotonic()
    for _ in range(4):
        pacer.wait()
    assert time.monotonic() - started >= 0.29


def test_output_must_have_the_agreed_structure():
    good = json.dumps(GOOD_INVOICE)
    assert reader.parse_output(good)["lines"][0]["quantity"] == "10"
    for bad in ["", "{}", good[:-5], json.dumps(GOOD_INVOICE | {"state": "approved"}),
                json.dumps(GOOD_INVOICE | {"grand_total": 882})]:  # fmt: skip
        with pytest.raises(InvalidOutput):
            reader.parse_output(bad)


def test_a_recording_is_replayed_only_while_nothing_changed(tmp_path, monkeypatch):
    saved = Response("answer", "model-a", 1, 2, 3)
    reader.save_recording(tmp_path / "a.json", b"file", saved)
    replayed = RecordedReader(tmp_path, "model-a").read(b"file", "image/png")
    assert replayed.raw_output == "answer"
    assert replayed.recorded

    with pytest.raises(CannotRead, match="no saved reading"):
        RecordedReader(tmp_path, "model-a").read(b"another file", "image/png")
    with pytest.raises(OutdatedRecording, match="model changed.*make eval-live"):
        RecordedReader(tmp_path, "model-b").read(b"file", "image/png")
    monkeypatch.setattr(reader, "PROMPT", "new prompt")
    with pytest.raises(OutdatedRecording, match="prompt changed"):
        RecordedReader(tmp_path, "model-a").read(b"file", "image/png")
