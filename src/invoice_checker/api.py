"""The web service. It turns requests into workflow calls and holds no rules of its own."""

from collections.abc import Iterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Annotated
from urllib.parse import unquote

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from invoice_checker import settings, store, workflow
from invoice_checker.checks import CHECKS
from invoice_checker.export import make_csv
from invoice_checker.files import MAX_BYTES, FileRefused, page_image
from invoice_checker.match import suggest
from invoice_checker.normalise import as_text
from invoice_checker.orders import OrderFileError
from invoice_checker.reader import ReadInvoice

SHOP = settings.load_shop()


@asynccontextmanager
async def start(app: FastAPI):
    with store.connect() as connection:
        store.create_schema(connection)
    yield


app = FastAPI(title="Invoice checker", lifespan=start)
# The app has no login, so only accept requests addressed to this computer (or, inside compose, to "api").
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "api"])


def database() -> Iterator[psycopg.Connection]:
    """One transaction for each request: saved if it works, undone if it fails."""
    with store.connect() as connection:
        yield connection


def reviewer(x_reviewer: Annotated[str, Header()]) -> str:
    """The typed-in name of the person. It is not a login.

    A web page on another site can't send this header here, so it can't change anything behind the user's back.
    """
    name = " ".join(unquote(x_reviewer).split())[:80]
    if not name:
        raise workflow.NotAllowed("Type your name first.")
    return name


Database = Annotated[psycopg.Connection, Depends(database, scope="function")]
Reviewer = Annotated[str, Depends(reviewer)]


@app.exception_handler(FileRefused)
def file_refused(request: Request, error: FileRefused) -> JSONResponse:
    return JSONResponse({"detail": [str(error)]}, 422)


@app.exception_handler(OrderFileError)
def order_file_refused(request: Request, error: OrderFileError) -> JSONResponse:
    return JSONResponse({"detail": error.problems}, 422)


@app.exception_handler(store.OrderConflict)
def order_conflict(request: Request, error: store.OrderConflict) -> JSONResponse:
    return JSONResponse({"detail": [str(error)]}, 409)


@app.exception_handler(workflow.NotAllowed)
def not_allowed(request: Request, error: workflow.NotAllowed) -> JSONResponse:
    return JSONResponse({"detail": [str(error)]}, 409 if isinstance(error, workflow.ChangedMeanwhile) else 400)


class Correction(BaseModel):
    version: int
    values: ReadInvoice  # the form has the same fields as a reading


class ItemChoice(BaseModel):
    version: int
    line_number: int
    item_code: str


class Decision(BaseModel):
    version: int
    decision: str
    reason: str = ""


def read_upload(file: UploadFile) -> bytes:
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise FileRefused(f"This file is larger than {MAX_BYTES // 1024 // 1024} MB.")
    return content


def need_invoice(connection: psycopg.Connection, invoice_id: int) -> dict:
    invoice = store.get_invoice(connection, invoice_id)
    if invoice is None:
        raise HTTPException(404, ["There is no such invoice."])
    return invoice


@app.get("/config")
def get_config(connection: Database) -> dict:
    return {"shop": SHOP.name, "timezone": SHOP.timezone, "reader": settings.reader_mode()}


@app.post("/orders")
def upload_orders(file: UploadFile, connection: Database, actor: Reviewer) -> dict:
    return workflow.import_orders(connection, read_upload(file), file.filename or "orders.csv", actor, SHOP)


@app.post("/invoices")
def upload_invoice(file: UploadFile, connection: Database, actor: Reviewer) -> dict:
    invoice_id, new = workflow.receive_file(connection, read_upload(file), file.filename or "invoice", actor)
    return {"invoice_id": invoice_id, "new": new}


@app.get("/invoices")
def get_invoices(connection: Database, state: str | None = None, search: str = "") -> list[dict]:
    rows = store.list_invoices(connection, [state] if state else None, search)
    return store.json_ready(rows)


@app.get("/queue")
def get_queue(connection: Database) -> list[dict]:
    """Invoices waiting for a person, with the largest money difference first."""
    queue = []
    for invoice in store.list_invoices(connection, ["needs_review"]):
        results = store.get_results(connection, invoice["invoice_id"], invoice["version"])
        amounts = [result.amount_difference for result in results if result.amount_difference is not None]
        invoice["amount_difference"] = max(amounts, key=abs, default=Decimal(0))
        invoice["reasons"] = workflow.review_reasons(connection, invoice, results)
        queue.append(invoice)
    queue.sort(key=lambda invoice: (-abs(invoice["amount_difference"]), invoice["invoice_id"]))
    return store.json_ready(queue)


@app.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: int, connection: Database) -> dict:
    """Everything the review page shows."""
    invoice = need_invoice(connection, invoice_id)
    values = store.get_values(connection, invoice_id)
    results = store.get_results(connection, invoice_id, invoice["version"])
    order = store.find_order(connection, invoice["order_number"])
    order_lines = {line.line_id: line for line in order.lines} if order else {}
    items = []
    for row, line in zip(store.get_line_rows(connection, invoice_id), values.lines, strict=True):
        ordered = order_lines.get(row["order_line_id"])
        items.append(
            {
                "line_number": line.line_number,
                "match_method": row["match_method"],
                "ordered": vars(ordered) if ordered else None,
                "suggestions": [item.item_code for item in suggest(line, order.lines)] if order and not ordered else [],
            }
        )
    reading = store.last_reading(connection, invoice_id)
    done = {result.check_name for result in results}
    return store.json_ready(
        {
            "invoice": invoice,
            "values": as_text(values),
            "items": items,
            "order": {"order_number": order.order_number, "supplier_name": order.supplier_name,
                      "supplier_gstin": order.supplier_gstin, "lines": [vars(line) for line in order.lines]}
            if order else None,
            "results": [vars(result) for result in results],
            "not_checked": [name for name, _, _ in CHECKS if name not in done] if results else [],
            "reasons": workflow.review_reasons(connection, invoice, results),
            "reading": {key: reading[key] for key in ("model", "recorded", "error")} if reading else None,
            "events": store.get_events(connection, invoice_id),
        }
    )  # fmt: skip


@app.get("/invoices/{invoice_id}/pages/{page_number}")
def get_page(invoice_id: int, page_number: int, connection: Database) -> Response:
    invoice = need_invoice(connection, invoice_id)
    if not 1 <= page_number <= invoice["page_count"]:
        raise HTTPException(404, ["There is no such page."])
    return Response(page_image(invoice["file_sha256"], page_number), media_type="image/jpeg")


@app.put("/invoices/{invoice_id}/values")
def correct(invoice_id: int, body: Correction, connection: Database, actor: Reviewer) -> dict:
    values = body.values.model_dump()
    return {"version": workflow.correct_values(connection, invoice_id, body.version, values, actor, SHOP)}


@app.post("/invoices/{invoice_id}/items")
def confirm_item(invoice_id: int, body: ItemChoice, connection: Database, actor: Reviewer) -> dict:
    version = workflow.confirm_item(
        connection, invoice_id, body.version, body.line_number, body.item_code, actor, SHOP
    )  # fmt: skip
    return {"version": version}


@app.post("/invoices/{invoice_id}/decision")
def decide(invoice_id: int, body: Decision, connection: Database, actor: Reviewer) -> Response:
    message = workflow.decide(connection, invoice_id, body.version, body.decision, body.reason, actor, SHOP)
    # The new problems are saved, so this is a normal answer and not an error that would undo them.
    return JSONResponse({"detail": [message]}, 409) if message else JSONResponse({"state": body.decision})


@app.get("/export.csv")
def export(connection: Database) -> Response:
    headers = {"Content-Disposition": 'attachment; filename="accepted-invoices.csv"'}
    return Response(make_csv(store.list_accepted(connection)), media_type="text/csv", headers=headers)
