"""Settings from the environment and config/shop.yaml."""

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

# Port 5433, so it doesn't clash with a Postgres already using 5432. Local use only.
DEFAULT_DATABASE_URL = "postgresql://invoice:invoice@127.0.0.1:5433/invoice"


def database_url() -> str:
    return os.getenv("DATABASE_URL") or DEFAULT_DATABASE_URL


def storage_folder() -> Path:
    """Where uploaded files are kept. Never committed."""
    return Path(os.getenv("STORAGE_DIR") or ROOT / "storage" / "files")


def reader_mode() -> str:
    """'live' reads with Gemini. 'recorded' replays saved responses and needs no key."""
    return os.getenv("READER") or ("live" if os.getenv("GEMINI_API_KEY") else "recorded")


def gemini_model() -> str:
    return os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"


def requests_per_minute() -> float:
    """Keep this below the limit shown for your project in Google AI Studio."""
    return float(os.getenv("GEMINI_REQUESTS_PER_MINUTE") or 10)


@dataclass(frozen=True)
class Shop:
    name: str
    gstin: str
    timezone: str
    line_tolerance: Decimal
    invoice_tolerance: Decimal


def load_shop(path: Path = ROOT / "config" / "shop.yaml") -> Shop:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Shop(
        **config["shop"],
        line_tolerance=Decimal(config["tolerances"]["line"]),
        invoice_tolerance=Decimal(config["tolerances"]["invoice"]),
    )
