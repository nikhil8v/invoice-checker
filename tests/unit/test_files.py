import io

import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from invoice_checker import files
from invoice_checker.files import FileRefused, inspect_file


def make_pdf(pages: int = 1, password: str | None = None, picture: bool = False, text: bool = True) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(400, 600), encrypt=StandardEncryption(password) if password else None)
    for _ in range(pages):
        if picture:
            canvas.drawImage(ImageReader(Image.new("RGB", (40, 60), "white")), 0, 0, 400, 600)
        if text:
            canvas.drawString(50, 500, "Invoice number A-1, total 100.00")
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def make_image(kind: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (30, 20), "white").save(buffer, kind)
    return buffer.getvalue()


def test_good_files():
    info = inspect_file(make_pdf(pages=5))
    assert (info.mime_type, info.source_type, info.page_count) == ("application/pdf", "digital_pdf", 5)
    assert inspect_file(make_image("JPEG")).mime_type == "image/jpeg"
    assert inspect_file(make_image("PNG")).source_type == "image"


@pytest.mark.parametrize("text", [True, False])
def test_a_scan_is_not_treated_as_digital_even_with_hidden_text(text):
    assert inspect_file(make_pdf(picture=True, text=text)).source_type == "scanned_pdf"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (make_pdf(password="secret"), "has a password"),
        (make_pdf(pages=6), "6 pages"),
        (b"", "empty"),
        (b"MZ this is a program renamed to invoice.pdf", "isn't a PDF, JPEG or PNG"),
        (b"%PDF-1.7 but nothing after it", "damaged"),
        (make_image("PNG")[:40], "damaged"),
        (b"%PDF-" + b"0" * files.MAX_BYTES, "larger than"),
    ],
)
def test_refused_files(content, message):
    with pytest.raises(FileRefused, match=message):
        inspect_file(content)


def test_a_huge_picture_is_refused_before_it_is_unpacked(monkeypatch):
    monkeypatch.setattr(files, "MAX_PIXELS", 100)
    with pytest.raises(FileRefused, match="too large"):
        inspect_file(make_image("PNG"))


def test_saving_twice_keeps_one_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    content = make_pdf()
    sha256 = inspect_file(content).sha256
    files.save_file(content, sha256)
    files.save_file(content, sha256)
    assert [path.name for path in tmp_path.iterdir()] == [sha256]
    assert files.read_file(sha256) == content
    assert files.page_image(sha256, 1).startswith(b"\xff\xd8")
    assert pdfium.PdfDocument(content)
