"""The background program that reads uploaded invoices, one at a time.

The jobs table is the queue. If a worker stops halfway, its job is free again after LOCK_SECONDS. Doing the
same job twice is safe, because a finished invoice is left alone.
"""

import logging
import time

import psycopg

from invoice_checker import store, workflow
from invoice_checker.files import read_file, real_type
from invoice_checker.reader import (
    PROMPT_VERSION,
    CannotRead,
    InvalidOutput,
    Reader,
    TemporaryError,
    make_reader,
    parse_output,
)
from invoice_checker.settings import Shop, load_shop

LOCK_SECONDS = 180  # longer than one call can take, including the wait for its turn
MAX_ATTEMPTS = 5
MAX_INVALID = 2  # the first answer and one retry
IDLE_SECONDS = 1

log = logging.getLogger("worker")


def wait_before_retry(attempts: int, asked: float | None) -> float:
    """Wait 15, 30, 60 and then 120 seconds, or longer if Google asks for it."""
    return max(asked or 0, 15 * 2 ** (attempts - 1))


def process_job(connection: psycopg.Connection, job: dict, reader: Reader, shop: Shop) -> str:
    """Read one invoice. Returns what happened. Each step is saved before the slow call starts."""
    invoice_id, error, failed_for_good, wait = job["invoice_id"], None, False, None
    invoice = store.get_invoice(connection, invoice_id)
    if invoice["state"] not in ("uploaded", "reading"):  # finished by a worker that then stopped
        store.finish_job(connection, job, "done")
        connection.commit()
        return "already done"
    workflow.start_reading(connection, invoice_id)
    connection.commit()

    details = {"model": reader.model, "prompt_version": PROMPT_VERSION, "recorded": reader.recorded}
    if job["attempts"] > MAX_ATTEMPTS:  # only happens if a worker stopped halfway every time
        error, failed_for_good = "Reading stopped halfway too many times", True
    else:
        try:
            content = read_file(invoice["file_sha256"])
            response = reader.read(content, real_type(content))
            details |= {
                "raw_output": response.raw_output,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "duration_ms": response.duration_ms,
            }
            values = parse_output(response.raw_output)
        except TemporaryError as problem:
            error, wait = str(problem), problem.wait_seconds
            failed_for_good = job["attempts"] >= MAX_ATTEMPTS
        except InvalidOutput as problem:
            error, wait = str(problem), 0
            failed_for_good = store.count_invalid_readings(connection, invoice_id) + 1 >= MAX_INVALID
        except CannotRead as problem:
            error, failed_for_good = str(problem), True
        except OSError:
            error, failed_for_good = "The saved file is missing", True

    # Everything below is one transaction: the reading, the values, the state and the job.
    store.add_reading(connection, invoice_id, **details, error=error)
    if error is None:
        outcome = workflow.finish_reading(connection, invoice_id, values, shop)
        store.finish_job(connection, job, "done")
    elif failed_for_good:
        workflow.fail_reading(connection, invoice_id, f"{error}.", shop)
        store.finish_job(connection, job, "failed")
        outcome = f"failed: {error}"
    else:
        seconds = 0 if wait == 0 else wait_before_retry(job["attempts"], wait)
        store.retry_job(connection, job, seconds)
        outcome = f"will retry in {seconds:.0f} s: {error}"
    connection.commit()
    return outcome


def process_next(connection: psycopg.Connection, reader: Reader, shop: Shop, invoice_id: int | None = None) -> bool:
    """Do one job if there is one. Returns False when nothing is waiting."""
    job = store.claim_job(connection, LOCK_SECONDS, invoice_id)
    connection.commit()
    if job is None:
        return False
    outcome = process_job(connection, job, reader, shop)
    log.info("invoice %s: %s", job["invoice_id"], outcome)  # never log invoice values
    return True


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    reader, shop = make_reader(), load_shop()
    log.info("worker started with %s readings", "recorded" if reader.recorded else "live")
    while True:
        try:
            with store.connect() as connection:
                while True:
                    if not process_next(connection, reader, shop):
                        time.sleep(IDLE_SECONDS)
        except psycopg.OperationalError:
            log.warning("lost the database, trying again in 3 seconds")
            time.sleep(3)
        except Exception:
            # The job stays locked and is tried again later, so one bad file can't stop the others.
            log.exception("a job stopped unexpectedly")


if __name__ == "__main__":
    run()
