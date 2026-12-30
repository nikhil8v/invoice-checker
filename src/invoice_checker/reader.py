"""Read an invoice with Gemini, or replay a saved response.

Both readers have the same `read` method, so the rest of the app doesn't know which one it has.
"""

import base64
import hashlib
import json
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from google import genai
from google.genai import _interactions_errors as gemini_errors
from google.genai import types
from pydantic import BaseModel, ConfigDict, ValidationError

from invoice_checker import settings

PROMPT_VERSION = "read_v1"
PROMPT = (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.txt").read_text(encoding="utf-8")
RECORDINGS = settings.ROOT / "evals" / "recordings"
TIMEOUT_SECONDS = 60


class ReadLine(BaseModel):
    """One row of the item table. Every value is text as printed, or null."""

    model_config = ConfigDict(extra="forbid")
    item_code: str | None
    description: str | None
    hsn: str | None
    quantity: str | None
    unit: str | None
    unit_price: str | None
    discount: str | None
    taxable_amount: str | None
    tax_rate: str | None


class ReadInvoice(BaseModel):
    """What the model must return."""

    model_config = ConfigDict(extra="forbid")
    supplier_name: str | None
    supplier_gstin: str | None
    buyer_gstin: str | None
    invoice_number: str | None
    invoice_date: str | None
    order_number: str | None
    taxable_total: str | None
    cgst_total: str | None
    sgst_total: str | None
    igst_total: str | None
    other_charges: str | None
    other_charges_tax_rate: str | None
    round_off: str | None
    grand_total: str | None
    lines: list[ReadLine]


SCHEMA = ReadInvoice.model_json_schema()


@dataclass(frozen=True)
class Response:
    """What came back from one call, before it is checked."""

    raw_output: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int
    recorded: bool = False


class TemporaryError(Exception):
    """The call may work later: a rate limit, a timeout or a fault at Google."""

    def __init__(self, message: str, wait_seconds: float | None = None):
        self.wait_seconds = wait_seconds
        super().__init__(message)


class CannotRead(Exception):
    """Trying again won't help."""


class InvalidOutput(Exception):
    """The model answered, but not in the agreed structure."""


class OutdatedRecording(Exception):
    """The model, prompt or structure changed after this response was saved."""


class Reader(Protocol):
    model: str
    recorded: bool

    def read(self, content: bytes, mime_type: str) -> Response: ...


def parse_output(raw_output: str) -> dict:
    """Check the model's answer against the agreed structure."""
    try:
        return ReadInvoice.model_validate_json(raw_output).model_dump()
    except ValidationError as error:
        first = error.errors()[0]
        place = ".".join(map(str, first["loc"])) or "the whole answer"
        raise InvalidOutput(f"The model's answer has the wrong structure at {place}: {first['msg']}") from None


class Pacer:
    """Space calls evenly, so they stay within a limit for each minute."""

    def __init__(self, per_minute: float):
        self.gap = 60 / per_minute
        self.next_start = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            start = max(time.monotonic(), self.next_start)
            self.next_start = start + self.gap
        time.sleep(max(0.0, start - time.monotonic()))


class GeminiReader:
    """Reads with Google's Gemini API. One call for each `read`: the worker decides about retries."""

    recorded = False

    def __init__(self, api_key: str, model: str, per_minute: float, base_url: str | None = None):
        self.model = model
        self.pacer = Pacer(per_minute)
        # attempts=1 turns off the library's own retries, which would use up the free limits unseen.
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(base_url=base_url, retry_options=types.HttpRetryOptions(attempts=1)),
        )

    def read(self, content: bytes, mime_type: str) -> Response:
        self.pacer.wait()
        started = time.monotonic()
        try:
            result = self.client.interactions.create(
                model=self.model,
                input=[
                    {"type": "text", "text": PROMPT},
                    {
                        "type": "document" if mime_type == "application/pdf" else "image",
                        "data": base64.b64encode(content).decode("ascii"),
                        "mime_type": mime_type,
                    },
                ],
                response_format={"type": "text", "mime_type": "application/json", "schema": SCHEMA},
                store=False,  # Google would otherwise keep the request
                timeout=TIMEOUT_SECONDS,
            )
        except gemini_errors.APITimeoutError:
            raise TemporaryError(f"Gemini didn't answer within {TIMEOUT_SECONDS} seconds") from None
        except gemini_errors.APIStatusError as error:
            if error.status_code == 429:
                raise TemporaryError("The Gemini limit was reached", retry_after(error)) from None
            if error.status_code >= 500 or error.status_code == 408:
                raise TemporaryError(f"Gemini had a fault (error {error.status_code})") from None
            raise CannotRead(f"Gemini refused the request (error {error.status_code})") from None
        except gemini_errors.GeminiNextGenAPIClientError as error:
            raise TemporaryError(f"Couldn't reach Gemini ({type(error).__name__})") from None
        usage = result.usage
        output_tokens = None
        if usage and usage.total_output_tokens is not None:
            output_tokens = usage.total_output_tokens + (usage.total_thought_tokens or 0)  # both are billed
        return Response(
            raw_output=result.output_text or "",
            model=self.model,
            input_tokens=usage.total_input_tokens if usage else None,
            output_tokens=output_tokens,
            duration_ms=round((time.monotonic() - started) * 1000),
        )


def retry_after(error: gemini_errors.APIStatusError) -> float:
    """How long Google asks us to wait. A minute if it doesn't say, because limits reset each minute."""
    try:
        return max(1.0, float(error.response.headers["retry-after"]))
    except (KeyError, ValueError):
        return 60.0


def fingerprint(model: str, content: bytes) -> dict[str, str]:
    """Everything that affects the model's answer. If any of it changes, a saved response is out of date."""

    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    return {
        "model": model,
        "prompt": digest(PROMPT.encode()),
        "schema": digest(json.dumps(SCHEMA, sort_keys=True).encode()),
        "file": digest(content),
    }


def save_recording(path: Path, content: bytes, response: Response) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "fingerprint": fingerprint(response.model, content),
        "recorded_on": time.strftime("%Y-%m-%d"),
        "response": asdict(response),
    }
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


class RecordedReader:
    """Replays saved responses, for the tests, the scoring and the demo. Never uses the network."""

    recorded = True

    def __init__(self, folder: Path = RECORDINGS, model: str | None = None):
        self.model = model or settings.gemini_model()
        self.records = {}
        for path in sorted(folder.rglob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            self.records[record["fingerprint"]["file"]] = record

    def read(self, content: bytes, mime_type: str) -> Response:
        expected = fingerprint(self.model, content)
        record = self.records.get(expected["file"])
        if record is None:
            raise CannotRead(
                "There is no saved reading for this file, so type the values in. "
                "Reading new files needs a free Gemini key"
            )
        if "failure" in record:  # one demo file shows what happens when reading fails
            raise CannotRead(record["failure"])
        changed = [name for name, value in expected.items() if record["fingerprint"][name] != value]
        if changed:
            raise OutdatedRecording(
                f"The {' and '.join(changed)} changed after this response was saved. "
                "Run 'make eval-live' and commit the new recordings."
            )
        return Response(**record["response"] | {"recorded": True})


def make_reader() -> Reader:
    """The reader chosen in the settings."""
    if settings.reader_mode() == "recorded":
        return RecordedReader()
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise SystemExit("Live reading needs GEMINI_API_KEY in .env. For a demo without a key, run 'make demo'.")
    return GeminiReader(key, settings.gemini_model(), settings.requests_per_minute())
