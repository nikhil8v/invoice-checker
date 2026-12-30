# /// script
# requires-python = ">=3.12"
# dependencies = ["reportlab==5.2.0", "pillow==13.0.0", "pypdfium2==5.16.1", "numpy==2.6.0"]
# ///
"""Make the three synthetic invoices for the Phase 0 proof, with their true values.

Run: uv run tools/make_proof_samples.py
Every business, address and phone number is invented.
"""

import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).resolve().parent.parent / "sample_data" / "proof"
BASE36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
STYLES = getSampleStyleSheet()


def make_gstin(state: str, letters: str, digits: str, last: str) -> str:
    """Build a GSTIN with a correct check digit. The PAN's fourth letter is always Z,

    which is not a holder type the Income Tax Department uses.
    """
    first14 = f"{state}{letters[:3]}Z{letters[3]}{digits}{last}1Z"
    total = 0
    for position, char in enumerate(first14):
        product = BASE36.index(char) * (1 if position % 2 == 0 else 2)
        total += product // 36 + product % 36
    return first14 + BASE36[(36 - total % 36) % 36]


def money(value: Decimal) -> str:
    """Print an amount with Indian commas, such as 1,23,456.00."""
    text = f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP):.2f}"
    sign = "-" if text.startswith("-") else ""
    whole, paise = text.lstrip("-").split(".")
    groups = [whole[-3:]]
    whole = whole[:-3]
    while whole:
        groups.insert(0, whole[-2:])
        whole = whole[:-2]
    return f"{sign}{','.join(groups)}.{paise}"


BUYER_GSTIN = make_gstin("29", "QRTK", "4821", "M")
BUYER = "Kaveri Corner Provision Store<br/>14 Lantern Street, Bengaluru, Karnataka"

INVOICES = {
    "clean": {
        "supplier": "Zentari Foods Distributors",
        "address": "Plot 7, Marigold Estate, Mysuru, Karnataka. Ph 00000 11122",
        "supplier_gstin": make_gstin("29", "XQVF", "3105", "K"),
        "number": "ZFD/26-27/0418",
        "date": "05/11/2026",
        "order": "PO-2026-0117",
        "buyer_gstin": BUYER_GSTIN,
        "interstate": False,
        "freight": None,
        # item code, description, HSN, quantity, unit, price, discount %, tax rate %
        "lines": [
            ("ZF-101", "Toor Dal 1 kg pouch", "0713", "40", "PCS", "142.00", None, "5"),
            ("ZF-118", "Sunflower Oil 1 L", "1512", "24", "PCS", "156.50", None, "5"),
            ("ZF-204", "Glucose Biscuit 800 g", "1905", "60", "PCS", "48.00", None, "5"),
            ("ZF-330", "Washing Powder 1 kg", "3402", "18", "PCS", "92.00", None, "18"),
        ],
    },
    "busy": {
        "supplier": "Brindavale Wholesale Traders",
        "address": "Godown 3-B, Old Mill Road, Hubballi, Karnataka. Ph 00000 33344",
        "supplier_gstin": make_gstin("29", "WXYB", "7716", "R"),
        "number": "BWT-2627-001093",
        "date": "18-Nov-2026",
        "order": "PO-2026-0124",
        "buyer_gstin": BUYER_GSTIN,
        "interstate": False,
        "freight": "350.00",
        "lines": [
            ("B0071", "BASMATI RICE PREM 5KG", "1006", "150", "BAG", "548.00", "4", "5"),
            ("B0085", "SONA MASOORI 25KG", "1006", "60", "BAG", "1325.00", "2.5", "0"),
            ("B0112", "TEA DUST STRONG 500GM", "0902", "48", "PKT", "214.75", None, "5"),
            ("B0113", "TEA DUST STRONG 250GM", "0902", "96", "PKT", "109.25", None, "5"),
            ("B0240", "TOILET SOAP SANDAL 4X100GM", "3401", "72", "PKT", "138.00", "7.5", "5"),
            ("B0307", "FLOOR CLNR CITRUS 975ML", "3402", "36", "BTL", "168.40", "10", "18"),
            ("B0308", "FLOOR CLNR PINE 975ML", "3402", "36", "BTL", "168.40", "10", "18"),
            ("B0419", "AGARBATTI MOGRA 120 STK", "3307", "144", "BOX", "46.10", "3", "5"),
            ("B0555", "LED BULB 9W B22", "8539", "50", "PCS", "71.00", None, "18"),
        ],
    },
    "photo": {
        "supplier": "Pallavar Spice Mills",
        "address": "82 Tamarind Lane, Madurai, Tamil Nadu. Ph 00000 55566",
        "supplier_gstin": make_gstin("33", "VKJP", "9043", "D"),
        "number": "PSM/1187",
        "date": "02.12.2026",
        "order": "PO-2026-0131",
        # The buyer's GSTIN is left off on purpose: the model must return null.
        "buyer_gstin": None,
        "interstate": True,
        "freight": None,
        "lines": [
            ("P-11", "Chilli Powder 500 g", "0904", "30", "PKT", "168.00", None, "5"),
            ("P-14", "Turmeric Powder 200 g", "0910", "50", "PKT", "58.50", None, "5"),
            ("P-23", "Coriander Seed 1 kg", "0909", "15", "PKT", "187.00", None, "5"),
            ("P-31", "Black Pepper 100 g", "0904", "36", "PKT", "112.25", None, "5"),
        ],
    },
}


def work_out(invoice: dict) -> dict:
    """Calculate the amounts and return every value exactly as it will be printed."""
    paise = Decimal("0.01")
    lines = []
    taxable_total = Decimal(0)
    tax_total = Decimal(0)  # IGST, or CGST alone when the sale is inside the state
    parts = 1 if invoice["interstate"] else 2

    def tax_on(amount: Decimal, rate: Decimal) -> Decimal:
        return (amount * rate / 100 / parts).quantize(paise, ROUND_HALF_UP)

    for code, description, hsn, quantity, unit, price, discount, rate in invoice["lines"]:
        gross = Decimal(quantity) * Decimal(price)
        taxable = (gross * (100 - Decimal(discount or 0)) / 100).quantize(paise, ROUND_HALF_UP)
        taxable_total += taxable
        tax_total += tax_on(taxable, Decimal(rate))
        lines.append(
            {
                "item_code": code,
                "description": description,
                "hsn": hsn,
                "quantity": quantity,
                "unit": unit,
                "unit_price": money(Decimal(price)),
                "discount": f"{discount}%" if discount else None,
                "taxable_amount": money(taxable),
                "tax_rate": f"{rate}%",
            }
        )
    freight = Decimal(invoice["freight"] or 0)
    tax_total += tax_on(freight, Decimal(18))
    exact = taxable_total + freight + tax_total * parts
    total = exact.quantize(Decimal(1), ROUND_HALF_UP)
    tax = money(tax_total)
    return {
        "supplier_name": invoice["supplier"],
        "supplier_gstin": invoice["supplier_gstin"],
        "buyer_gstin": invoice["buyer_gstin"],
        "invoice_number": invoice["number"],
        "invoice_date": invoice["date"],
        "order_number": invoice["order"],
        "taxable_total": money(taxable_total),
        "cgst_total": None if invoice["interstate"] else tax,
        "sgst_total": None if invoice["interstate"] else tax,
        "igst_total": tax if invoice["interstate"] else None,
        "other_charges": money(freight) if invoice["freight"] else None,
        "round_off": money(total - exact),
        "grand_total": money(total),
        "lines": lines,
    }


def draw_pdf(name: str, invoice: dict, truth: dict, path: Path) -> None:
    """Draw the invoice. The busy one uses small type and a crowded grid."""
    busy = name == "busy"
    size = 6.5 if busy else 9
    normal = STYLES["Normal"].clone("n", fontSize=size + 0.5, leading=size + 3)
    title = STYLES["Title"].clone("t", fontSize=13 if busy else 17, spaceAfter=2)
    buyer = f"<b>Bill to:</b> {BUYER}"
    if truth["buyer_gstin"]:
        buyer += f"<br/>GSTIN: {truth['buyer_gstin']}"
    details = (
        f"<b>Invoice No:</b> {truth['invoice_number']}<br/><b>Date:</b> {truth['invoice_date']}"
        f"<br/><b>{'Buyer Ref / P.O.' if busy else 'Order No'}:</b> {truth['order_number']}"
    )
    if busy:
        details += "<br/>E-way Bill: 0000 1111 2222<br/>Vehicle: KA-00-XX-0000<br/>Due: 18-Dec-2026"
    header = Table([[Paragraph(buyer, normal), Paragraph(details, normal)]], colWidths=[105 * mm, 75 * mm])
    header.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (-1, -1), 0.5, colors.grey)])
    )

    show_discount = any(line["discount"] for line in truth["lines"])
    rows = [
        ["#", "Code", "Description", "HSN", "Qty", "Unit", "Rate"]
        + (["Disc"] if show_discount else [])
        + ["Taxable", "GST"]
    ]
    for number, line in enumerate(truth["lines"], 1):
        rows.append(
            [
                str(number),
                line["item_code"],
                line["description"],
                line["hsn"],
                line["quantity"],
                line["unit"],
                line["unit_price"],
            ]
            + ([line["discount"] or ""] if show_discount else [])
            + [line["taxable_amount"], line["tax_rate"]]
        )
    items = Table(rows, repeatRows=1)
    items.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), size),
                ("ALIGN", (6, 0), (-1, -1), "RIGHT"),
                ("ALIGN", (4, 0), (4, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("TOPPADDING", (0, 0), (-1, -1), 1 if busy else 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1 if busy else 4),
            ]
        )
    )
    labels = [
        ("Taxable value", "taxable_total"),
        ("Freight (GST 18%)", "other_charges"),
        ("CGST", "cgst_total"),
        ("SGST", "sgst_total"),
        ("IGST", "igst_total"),
        ("Round off", "round_off"),
        ("GRAND TOTAL (Rs.)", "grand_total"),
    ]
    totals = Table(
        [[label, truth[key]] for label, key in labels if truth[key]],
        hAlign="RIGHT",
        colWidths=[45 * mm, 32 * mm],
    )
    totals.setStyle(
        TableStyle(
            [
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), size + 0.5),
                ("FONT", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.grey),
            ]
        )
    )
    story = [
        Paragraph("TAX INVOICE", STYLES["Heading4"]),
        Paragraph(truth["supplier_name"], title),
        Paragraph(f"{invoice['address']}<br/>GSTIN: {truth['supplier_gstin']}", normal),
        Spacer(1, 4 * mm),
        header,
        Spacer(1, 4 * mm),
        items,
        Spacer(1, 3 * mm),
        totals,
        Spacer(1, 6 * mm),
    ]
    if busy:
        story.append(
            Paragraph(
                "Terms: 30 days. Interest 18% p.a. after due date. Previous balance Rs. 12,480.00 "
                "(not included above). Goods once sold are not taken back.",
                normal,
            )
        )
    story.append(Paragraph("SYNTHETIC SAMPLE - NOT A REAL INVOICE", normal))
    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="Synthetic invoice",
        invariant=1,
    ).build(story)


def make_poor_photo(pdf_path: Path, jpg_path: Path) -> None:
    """Turn a page into a tilted, shadowed, blurred, noisy, low-quality JPEG."""
    page = pdfium.PdfDocument(pdf_path)[0].render(scale=2.0).to_pil().convert("RGB")
    page = page.crop((0, 0, page.width, int(page.height * 0.62)))
    page = page.rotate(3.2, expand=True, fillcolor=(96, 78, 62), resample=Image.Resampling.BICUBIC)
    width, height = page.size
    corners = (-25, -35, 20, height + 45, width + 45, height + 10, width + 5, 15)
    page = page.transform(
        (width, height), Image.Transform.QUAD, corners, Image.Resampling.BICUBIC, fillcolor=(96, 78, 62)
    )
    pixels = np.asarray(page.filter(ImageFilter.GaussianBlur(2.1)), dtype=float)
    across, down = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    shadow = 0.95 - 0.5 / (1 + np.exp(-12 * (across * 0.8 + down * 0.5 - 0.85)))
    noise = np.random.default_rng(7).normal(0, 14, pixels.shape)
    pixels = pixels * shadow[..., None] * np.array([1.0, 0.96, 0.86]) + noise
    Image.fromarray(np.clip(pixels, 0, 255).astype("uint8")).save(jpg_path, quality=20)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, invoice in INVOICES.items():
        truth = work_out(invoice)
        pdf_path = OUT / f"{name}.pdf"
        draw_pdf(name, invoice, truth, pdf_path)
        if name == "photo":
            make_poor_photo(pdf_path, OUT / "photo.jpg")
            pdf_path.unlink()
        (OUT / f"{name}.truth.json").write_text(
            json.dumps(truth, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"{name}: total {truth['grand_total']}, {len(truth['lines'])} lines")


if __name__ == "__main__":
    main()
