"""Make a local page for a person to compare 15 test invoices with their recorded answers.

Run: uv run python tools/make_check_sheet.py
Then open storage/check-sheet.html. The storage folder is not committed.
"""

import base64
import csv
import html
import io
import json
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "sample_data"


def pick(answers: list[dict]) -> list[dict]:
    """One mistake for each check, then correct invoices, preferring layouts not chosen yet."""
    chosen: list[dict] = []
    for answer in answers:
        if answer["mistake"] and answer["mistake"]["check"] not in {a["mistake"]["check"] for a in chosen}:
            chosen.append(answer)
    correct = [answer for answer in answers if not answer["mistake"]]
    while len(chosen) < 15:
        layouts = [answer["layout"] for answer in chosen]
        best = min(correct, key=lambda answer: layouts.count(answer["layout"]))
        correct.remove(best)
        chosen.append(best)
    return sorted(chosen, key=lambda answer: answer["file"])


def pages_as_images(path: Path) -> list[str]:
    if path.suffix == ".jpg":
        return [f"data:image/jpeg;base64,{base64.b64encode(path.read_bytes()).decode()}"]
    pages = []
    for page in pdfium.PdfDocument(path):
        buffer = io.BytesIO()
        page.render(scale=1.6).to_pil().convert("RGB").save(buffer, "JPEG", quality=85)
        pages.append(f"data:image/jpeg;base64,{base64.b64encode(buffer.getvalue()).decode()}")
    return pages


def cell(value: object) -> str:
    return "<i>not printed</i>" if value is None else html.escape(str(value))


def order_table(number: str | None) -> str:
    """The order lines, so that prices and quantities can be compared."""
    with (SAMPLES / "orders/test_orders.csv").open(encoding="utf-8", newline="") as file:
        rows = [row for row in csv.DictReader(file) if row["order_number"] == number]
    if not rows:
        return "<p>No order with this number.</p>"
    names = ["supplier_item_code", "description", "quantity", "unit", "unit_price", "tax_rate", "pack_size"]
    table = "<tr>" + "".join(f"<th>{name}" for name in names)
    for row in rows:
        table += "<tr>" + "".join(f"<td>{cell(row[name])}" for name in names)
    first = rows[0]
    return f"""<p><b>Order {cell(number)}</b>, {first["status"]}, {cell(first["supplier_name"])},
    {first["supplier_gstin"]}</p><table>{table}</table>"""


def section(answer: dict) -> str:
    printed, mistake, expected = answer["printed"], answer["mistake"], answer["expected"]
    header = "".join(f"<tr><th>{key}<td>{cell(value)}" for key, value in printed.items() if key != "lines")
    names = list(printed["lines"][0])
    lines = "<tr>" + "".join(f"<th>{name}" for name in names)
    for line in printed["lines"]:
        lines += "<tr>" + "".join(f"<td>{cell(line[name])}" for name in names)
    images = "".join(f'<img src="{source}">' for source in pages_as_images(SAMPLES / "invoices/test" / answer["file"]))
    return f"""<section><h2><label><input type="checkbox"> {answer["file"]}</label></h2>
    <p><b>Planted mistake:</b> {cell(mistake["what"]) if mistake else "none, this invoice is correct"}.
    <b>Oddity:</b> {cell(answer["oddity"] or "none")}. <b>Expected:</b> {expected["state"]},
    failing {", ".join(expected["failed_checks"]) or "nothing"}. {cell(" ".join(expected["notes"]))}</p>
    <div class="pair"><div>{images}</div><div><table>{header}</table><table>{lines}</table>
    {order_table(printed["order_number"])}</div></div></section>"""


def main() -> None:
    paths = sorted((SAMPLES / "answers/test").glob("*.json"))
    chosen = pick([json.loads(path.read_text(encoding="utf-8")) for path in paths])
    page = f"""<!doctype html><meta charset="utf-8"><title>Check 15 test invoices</title>
<style>body{{font:14px sans-serif;margin:24px}}.pair{{display:grid;grid-template-columns:1fr 1fr;gap:20px}}
img{{width:100%;border:1px solid #999}}table{{border-collapse:collapse;margin-bottom:12px;font-size:12px}}
td,th{{border:1px solid #ccc;padding:3px 6px;text-align:left}}
section{{border-top:3px solid #444;margin-top:32px}}</style>
<h1>Check 15 test invoices</h1><p>For each one, compare the picture with the recorded values. Confirm that the
planted mistake is really there and that nothing else is wrong. Write down any difference.</p>
{"".join(section(answer) for answer in chosen)}"""
    output = ROOT / "storage" / "check-sheet.html"
    output.parent.mkdir(exist_ok=True)
    output.write_text(page, encoding="utf-8")
    print(f"Open {output}\nInvoices: {', '.join(answer['file'] for answer in chosen)}")


if __name__ == "__main__":
    main()
