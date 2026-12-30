"""Replace generated images in the test set with real phone photos of the same printed invoices.

1. uv run python tools/phone_photos.py print    makes five PDFs in storage/print
2. Print them, photograph each one, and save the photos in storage/photos as test_02.jpg and so on
3. uv run python tools/phone_photos.py add      copies them into the test set without location data
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageOps

from sample_catalogue import SUPPLIERS
from sample_drawing import LAYOUTS, draw_pdf

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "sample_data"
RECORD = SAMPLES / "phone_photos.json"  # make_samples.py leaves these files alone
CHOSEN = ["test_02", "test_10", "test_16", "test_29", "test_39"]  # one for each of five layouts


def make_prints() -> None:
    folder = ROOT / "storage" / "print"
    folder.mkdir(parents=True, exist_ok=True)
    (ROOT / "storage" / "photos").mkdir(exist_ok=True)
    for name in CHOSEN:
        printed = json.loads((SAMPLES / f"answers/test/{name}.json").read_text(encoding="utf-8"))["printed"]
        supplier = next(s for s in SUPPLIERS.values() if s.name == printed["supplier_name"])
        draw_pdf(folder / f"{name}.pdf", LAYOUTS[supplier.layout], supplier.address, printed, None)
    print(f"Print the PDFs in {folder}")


def add_photos() -> None:
    added = json.loads(RECORD.read_text(encoding="utf-8")) if RECORD.exists() else []
    for name in CHOSEN:
        source = ROOT / "storage" / "photos" / f"{name}.jpg"
        if not source.exists():
            print(f"{name}: no photo found at {source}")
            continue
        with Image.open(source) as photo:
            # Turn the picture the right way up, then copy only its pixels: no location, camera or time.
            upright = ImageOps.exif_transpose(photo).convert("RGB")
        upright.thumbnail((2000, 2000))
        clean = Image.new("RGB", upright.size)
        clean.paste(upright)
        clean.save(SAMPLES / "invoices" / "test" / f"{name}.jpg", quality=80)
        added = sorted({*added, f"{name}.jpg"})
        print(f"{name}: added")
    RECORD.write_text(json.dumps(added, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    actions = {"print": make_prints, "add": add_photos}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]]()
