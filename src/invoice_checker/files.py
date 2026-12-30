"""Check an uploaded file and keep it under its SHA-256."""

import hashlib
import io
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageChops

from invoice_checker.settings import storage_folder

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 5
MAX_PIXELS = 50_000_000  # a small file can unpack into a huge picture and fill the memory

# PDFium can't be used by two threads at once.
PDFIUM_LOCK = threading.RLock()


class FileRefused(Exception):
    """The file can't be used. The message is shown to the user."""


@dataclass(frozen=True)
class FileInfo:
    sha256: str
    mime_type: str
    source_type: str  # digital_pdf, scanned_pdf or image
    page_count: int


def real_type(content: bytes) -> str | None:
    """Find the type from the first bytes. The file's name is never trusted."""
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def looks_scanned(page: pdfium.PdfPage) -> bool:
    """A scan is one big picture, sometimes with hidden text that a machine read from it."""
    text = page.get_textpage()
    has_little_text = text.count_chars() < 20
    width, height = page.get_size()
    for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = item.get_bounds()
        if (right - left) * (top - bottom) > width * height / 2:
            return True
    return has_little_text


def inspect_pdf(content: bytes) -> tuple[str, int]:
    with PDFIUM_LOCK:
        try:
            document = pdfium.PdfDocument(content)
        except pdfium.PdfiumError as error:
            if "password" in str(error).lower():
                raise FileRefused("This PDF has a password. Save a copy without one and upload that.") from None
            raise FileRefused("This PDF is damaged and can't be opened.") from None
        try:
            pages = len(document)
            if not 1 <= pages <= MAX_PAGES:
                raise FileRefused(f"This PDF has {pages} pages. The limit is {MAX_PAGES}.")
            scanned = any(looks_scanned(page) for page in document)
        except pdfium.PdfiumError:
            raise FileRefused("This PDF is damaged and can't be read.") from None
        finally:
            document.close()
    return ("scanned_pdf" if scanned else "digital_pdf"), pages


def inspect_file(content: bytes) -> FileInfo:
    """Check the size, real type and page count. Raises FileRefused with a plain reason."""
    if not content:
        raise FileRefused("This file is empty.")
    if len(content) > MAX_BYTES:
        raise FileRefused(f"This file is larger than {MAX_BYTES // 1024 // 1024} MB.")
    mime_type = real_type(content)
    if mime_type is None:
        raise FileRefused("This isn't a PDF, JPEG or PNG file, whatever its name says.")
    source_type, pages = "image", 1
    if mime_type == "application/pdf":
        source_type, pages = inspect_pdf(content)
    else:
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise FileRefused("This picture is too large. Take it again at a lower resolution.")
                image.load()
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise FileRefused("This picture is damaged and can't be opened.") from None
    return FileInfo(hashlib.sha256(content).hexdigest(), mime_type, source_type, pages)


def file_path(sha256: str) -> Path:
    return storage_folder() / sha256


def save_file(content: bytes, sha256: str) -> None:
    """Write to a temporary name first, so a crash never leaves half a file under the real name."""
    path = file_path(sha256)
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{sha256}.{os.getpid()}.{threading.get_ident()}.part")
    temporary.write_bytes(content)
    temporary.replace(path)


def read_file(sha256: str) -> bytes:
    return file_path(sha256).read_bytes()


def trim_margins(picture: Image.Image) -> Image.Image:
    """Cut away blank white edges, so the printed part is large enough to read on the screen."""
    blank = Image.new("RGB", picture.size, "white")
    box = ImageChops.difference(picture, blank).getbbox()
    if box is None:
        return picture
    left, top, right, bottom = box
    return picture.crop((max(left - 30, 0), max(top - 30, 0), right + 30, bottom + 30))


def page_image(sha256: str, page_number: int) -> bytes:
    """Return one page as a JPEG for the review screen. Pages count from 1."""
    content = read_file(sha256)
    if real_type(content) == "application/pdf":
        with PDFIUM_LOCK:
            document = pdfium.PdfDocument(content)
            try:
                picture = trim_margins(document[page_number - 1].render(scale=2.5).to_pil().convert("RGB"))
            finally:
                document.close()
    else:
        picture = Image.open(io.BytesIO(content))
    picture = picture.convert("RGB")
    picture.thumbnail((1800, 1800))
    buffer = io.BytesIO()
    picture.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()
