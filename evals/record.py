"""Read a set of sample invoices with Gemini and save each response.

Run: uv run python evals/record.py dev
Saved responses that are still up to date are kept, so stopping and starting again wastes no calls.
Only files in sample_data can be read, so a real invoice can't be sent by accident.
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from invoice_checker import reader, settings
from invoice_checker.files import real_type

SAMPLES = settings.ROOT / "sample_data" / "invoices"


def is_current(path: Path, content: bytes, model: str) -> bool:
    try:
        reader.RecordedReader(path.parent, model).read(content, "")
    except (reader.CannotRead, reader.OutdatedRecording):
        return False
    return True


def record_one(gemini: reader.GeminiReader, source: Path, target: Path) -> str:
    """Read one file, with a few tries for temporary errors and one more for a badly formed answer."""
    content = source.read_bytes()
    problem = ""
    invalid = 0
    for attempt in range(1, 5):
        try:
            response = gemini.read(content, real_type(content))
            reader.save_recording(target, content, response)  # a bad answer is a result too, so it is kept
            reader.parse_output(response.raw_output)
            return "ok"
        except reader.InvalidOutput as error:
            problem, invalid = f"INVALID: {error}", invalid + 1
            if invalid == 2:
                break
        except reader.TemporaryError as error:
            problem = f"FAILED: {error}"
            time.sleep(max(error.wait_seconds or 0, 10 * attempt))
        except reader.CannotRead as error:
            return f"FAILED: {error}"
    return problem


def record_set(name: str) -> bool:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        print("Live reading needs GEMINI_API_KEY in .env.")
        return False
    gemini = reader.GeminiReader(key, settings.gemini_model(), settings.requests_per_minute())
    folder = reader.RECORDINGS / name
    todo = []
    for source in sorted((SAMPLES / name).iterdir()):
        target = folder / f"{source.stem}.json"
        if not is_current(target, source.read_bytes(), gemini.model):
            todo.append((source, target))
    print(f"{name}: {len(todo)} to read, at most {settings.requests_per_minute():g} calls a minute", flush=True)
    good = True
    with ThreadPoolExecutor(max_workers=4) as pool:  # the pacer, not the number of threads, sets the speed
        results = pool.map(lambda item: record_one(gemini, *item), todo)
        for (source, _), result in zip(todo, results, strict=True):
            print(f"  {source.name}: {result}", flush=True)
            good = good and result == "ok"
    return good


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("dev", "test"):
        sys.exit(__doc__)
    sys.exit(0 if record_set(sys.argv[1]) else 1)
