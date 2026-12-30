"""Draw a synthetic invoice as a PDF, or as a realistic poor photo of one."""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, A5, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BUYER = "Kaveri Corner Provision Store<br/>14 Lantern Street, Bengaluru, Karnataka"

STANDARD_COLUMNS = {
    "row": "#", "item_code": "Code", "description": "Description", "hsn": "HSN", "quantity": "Qty",
    "unit": "Unit", "unit_price": "Rate", "discount": "Disc", "taxable_amount": "Taxable", "tax_rate": "GST",
}  # fmt: skip
STANDARD_LABELS = {
    "title": "TAX INVOICE", "number": "Invoice No", "date": "Date", "order": "Order No",
    "taxable_total": "Taxable value", "other_charges": "Freight", "cgst_total": "CGST", "sgst_total": "SGST",
    "igst_total": "IGST", "round_off": "Round off", "grand_total": "GRAND TOTAL (Rs.)",
}  # fmt: skip


@dataclass(frozen=True)
class Layout:
    date_format: str
    font: str = "Helvetica"
    bold: str = "Helvetica-Bold"
    size: float = 9
    page: tuple[float, float] = A4
    columns: dict[str, str] = field(default_factory=lambda: STANDARD_COLUMNS)
    labels: dict[str, str] = field(default_factory=dict)
    rate_format: str = "{}%"
    grid: str = "all"  # all, lines or none
    details_first: bool = False  # invoice number box before the supplier's name
    totals_side: str = "RIGHT"


LAYOUTS = {
    "classic": Layout("%d/%m/%Y"),
    "busy": Layout("%d-%b-%Y", size=6.5, labels={"order": "Buyer Ref / P.O."}),
    "plain": Layout(
        "%d %B %Y", font="Times-Roman", bold="Times-Bold", size=10, grid="none",
        columns={"description": "Particulars", "hsn": "HSN/SAC", "quantity": "Quantity", "unit": "Per",
                 "unit_price": "Price", "taxable_amount": "Amount", "tax_rate": "Tax %"},
        labels={"title": "Tax Invoice", "number": "Bill no.", "date": "Dated", "order": "Your order",
                "taxable_total": "Sub-total", "cgst_total": "Central tax (CGST)", "sgst_total": "State tax (SGST)",
                "round_off": "Rounding", "grand_total": "Amount payable Rs."},
    ),
    "boxed": Layout(
        "%d.%m.%Y", size=8, details_first=True, rate_format="{}.00",
        columns={"row": "Sl", "description": "Goods", "item_code": "Item No.", "hsn": "HSN", "tax_rate": "GST %",
                 "quantity": "Qty", "unit": "UOM", "unit_price": "Rate/Unit", "taxable_amount": "Taxable Amt"},
        labels={"number": "Inv. No.", "date": "Inv. Dt.", "order": "PO Ref", "other_charges": "Transport",
                "taxable_total": "Total before tax", "grand_total": "Invoice Total INR"},
    ),
    # Test set only.
    "wide": Layout(
        "%d-%m-%y", size=8.5, page=landscape(A4), grid="lines", totals_side="LEFT",
        columns={"row": "No", "item_code": "SKU", "description": "Product", "quantity": "Units", "unit": "UoM",
                 "hsn": "HSN", "tax_rate": "IGST", "unit_price": "List price", "discount": "Less",
                 "taxable_amount": "Net value"},
        labels={"title": "INVOICE (GST)", "number": "Document no.", "date": "Issued", "order": "Purchase order",
                "taxable_total": "Net total", "grand_total": "Total due (INR)"},
    ),
    "till": Layout(
        "%d %b %Y", font="Courier", bold="Courier-Bold", size=7, page=A5, grid="lines",
        columns={"item_code": "CODE", "description": "ITEM", "hsn": "HSN", "quantity": "QTY", "unit": "UN",
                 "unit_price": "RATE", "tax_rate": "TAX", "taxable_amount": "VALUE"},
        labels={"number": "BILL", "date": "DT", "order": "REF PO", "taxable_total": "VALUE", "round_off": "R/OFF",
                "grand_total": "TOTAL RS"},
    ),
}  # fmt: skip


def draw_pdf(path: Path, layout: Layout, address: str, printed: dict, note: str | None) -> None:
    labels = STANDARD_LABELS | layout.labels
    size = layout.size
    normal = ParagraphStyle("n", fontName=layout.font, fontSize=size + 0.5, leading=size + 3.5)
    heading = ParagraphStyle("h", fontName=layout.bold, fontSize=size + 7, leading=size + 11)
    margin = 9 * mm if layout.page == A5 else 14 * mm
    width = layout.page[0] - 2 * margin

    supplier = [
        Paragraph(printed["supplier_name"], heading),
        Paragraph(
            address + (f"<br/>GSTIN: {printed['supplier_gstin']}" if printed["supplier_gstin"] else ""),
            normal,
        ),
    ]
    details = "<br/>".join(
        f"<b>{labels[label]}:</b> {printed[key]}"
        for label, key in [("number", "invoice_number"), ("date", "invoice_date"), ("order", "order_number")]
        if printed[key]
    )
    buyer = f"<b>Bill to:</b> {BUYER}"
    if printed["buyer_gstin"]:
        buyer += f"<br/>GSTIN: {printed['buyer_gstin']}"
    box = TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (-1, -1), 0.5, colors.grey)])
    if layout.details_first:
        top = [
            Table([[Paragraph(details, normal), supplier]], colWidths=[width * 0.35, width * 0.65], style=box),
            Spacer(1, 2 * mm),
            Paragraph(buyer, normal),
        ]
    else:
        top = [*supplier, Spacer(1, 3 * mm),
               Table([[Paragraph(buyer, normal), Paragraph(details, normal)]],
                     colWidths=[width * 0.55, width * 0.45], style=box)]  # fmt: skip

    # Leave out the discount column when no line has one, as real billing software does.
    used = [key for key in layout.columns if key != "discount" or any(x["discount"] for x in printed["lines"])]
    rows = [[layout.columns[key] for key in used]]
    for number, line in enumerate(printed["lines"], 1):
        rows.append([str(number) if key == "row" else line[key] or "" for key in used])
    padding = 1.2 if size < 7.5 else 3
    style = [
        ("FONT", (0, 0), (-1, -1), layout.font, size), ("FONT", (0, 0), (-1, 0), layout.bold, size),
        ("TOPPADDING", (0, 0), (-1, -1), padding), ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
    ]  # fmt: skip
    for column, key in enumerate(used):
        if key in ("quantity", "unit_price", "discount", "taxable_amount", "tax_rate"):
            style.append(("ALIGN", (column, 0), (column, -1), "RIGHT"))
    if layout.grid == "all":
        style.append(("GRID", (0, 0), (-1, -1), 0.4, colors.grey))
    elif layout.grid == "lines":
        style.append(("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.lightgrey))
    style.append(("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black))
    items = Table(rows, repeatRows=1, style=style, hAlign="LEFT")

    totals = []
    for key in [
        "taxable_total",
        "other_charges",
        "cgst_total",
        "sgst_total",
        "igst_total",
        "round_off",
        "grand_total",
    ]:
        if printed[key]:
            label = labels[key]
            if key == "other_charges":
                label += f" (GST {printed['other_charges_tax_rate']})"
            totals.append([label, printed[key]])
    totals_table = Table(
        totals, hAlign=layout.totals_side, colWidths=[width * 0.27, width * 0.18],
        style=[("FONT", (0, 0), (-1, -1), layout.font, size + 0.5), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
               ("FONT", (0, -1), (-1, -1), layout.bold, size + 1), ("BOX", (0, 0), (-1, -1), 0.4, colors.grey),
               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)],
    )  # fmt: skip
    story = [Paragraph(f"<b>{labels['title']}</b>", normal), *top, Spacer(1, 4 * mm), items, Spacer(1, 3 * mm),
             totals_table, Spacer(1, 5 * mm)]  # fmt: skip
    if note:
        story.append(Paragraph(note, normal))
    story.append(Paragraph("SYNTHETIC SAMPLE - NOT A REAL INVOICE", normal))
    SimpleDocTemplate(
        str(path), pagesize=layout.page, leftMargin=margin, rightMargin=margin, topMargin=margin,
        bottomMargin=margin, title="Synthetic invoice", invariant=1,
    ).build(story)  # fmt: skip


def make_photo(pdf_path: Path, jpg_path: Path, seed: int) -> None:
    """Photograph a page badly: tilt, perspective, shadow, blur, noise and heavy compression."""
    rng = np.random.default_rng(seed)
    page = pdfium.PdfDocument(pdf_path)[0]
    # A phone photo has a similar number of pixels whatever the paper size.
    image = page.render(scale=1500 / max(page.get_size())).to_pil().convert("RGB")
    table = tuple(int(x) for x in rng.integers((60, 50, 40), (130, 110, 95)))
    image = image.rotate(rng.uniform(-4, 4), expand=True, fillcolor=table, resample=Image.Resampling.BICUBIC)
    width, height = image.size
    move = rng.uniform(-35, 35, 8)
    corners = tuple(np.array([0, 0, 0, height, width, height, width, 0]) + move)
    image = image.transform((width, height), Image.Transform.QUAD, corners, Image.Resampling.BICUBIC, fillcolor=table)
    pixels = np.asarray(image.filter(ImageFilter.GaussianBlur(rng.uniform(0.7, 1.4))), dtype=float)
    across, down = np.meshgrid(np.linspace(-1, 1, width), np.linspace(-1, 1, height))
    angle = rng.uniform(0, 2 * np.pi)
    edge = across * np.cos(angle) + down * np.sin(angle) - rng.uniform(-0.3, 0.6)
    shadow = 0.97 - rng.uniform(0.2, 0.5) / (1 + np.exp(-8 * edge))
    warm = np.array([1.0, rng.uniform(0.94, 1.0), rng.uniform(0.84, 0.98)])
    pixels = pixels * shadow[..., None] * warm + rng.normal(0, rng.uniform(4, 10), pixels.shape)
    Image.fromarray(np.clip(pixels, 0, 255).astype("uint8")).save(jpg_path, quality=int(rng.integers(28, 60)))
