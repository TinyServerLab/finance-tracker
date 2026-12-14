"""Receipt image/PDF -> structured data, with one of three readers:

- claude:    Claude vision via the API (most accurate; the image leaves the Pi)
- ollama:    a local vision model served by Ollama (private, slow on a Pi)
- tesseract: local OCR + regex parsing (private, fast; items are rough)

The result is only a draft: nothing reaches the ledger until a person
reviews it on the receipt review page."""
import base64
import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Literal, Optional, get_args

import anthropic
from pydantic import BaseModel

from app.config import settings
from app.utils.receipt_parse import parse_receipt_text

MODEL = "claude-opus-5-5"

ProductGroup = Literal[
    "Dairy", "Staples", "Vegetables", "Fruits", "Meat & Fish", "Snacks & Beverages",
    "Personal Care", "Household", "Medicine", "Dining", "Other",
]
PRODUCT_GROUPS = list(get_args(ProductGroup))


class ExtractedItem(BaseModel):
    raw_name: str
    product_name: str
    product_group: ProductGroup
    base_unit: Literal["g", "ml", "pc"]
    pack_size: float
    quantity: float
    line_total: float


class ExtractedReceipt(BaseModel):
    merchant: str
    receipt_date: Optional[str]
    total: float
    category: Optional[str]
    items: list[ExtractedItem]


class ReceiptExtractionError(Exception):
    """Message is safe to show the user."""


PROMPT = """Read this shopping receipt or bill and extract it.

- merchant: the store's short brand name as a shopper would say it (e.g. "DMart", "Reliance Fresh", "Swiggy"), not the legal company name.
- receipt_date: the bill date as YYYY-MM-DD, or null if none is printed.
- total: the final amount paid.
- category: the best match from this list, or null if none fits: {categories}
- items: one entry per purchased line. Leave out subtotals, tax summaries, round-off, payment and loyalty lines.
  - raw_name: the line's text exactly as printed.
  - product_name: a clean, specific name a person would recognise, keeping brand and variant but not the size (e.g. "Amul Taaza Toned Milk", "Tomato", "Tata Salt").
  - product_group: the closest group.
  - base_unit and pack_size: the size of one pack in grams (g), millilitres (ml) or pieces (pc); convert kg and L (1 kg = 1000 g). For loose goods sold by weight, pack_size is the weight bought and quantity is 1. Use pc with pack_size 1 when there is no size, such as a restaurant dish.
  - quantity: the number of packs bought.
  - line_total: the amount paid for the line after any line discount, including tax when the printed line price includes it."""

_client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY when a request is made


def engine() -> str:
    if settings.ocr_engine != "auto":
        return settings.ocr_engine
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    return "ollama" if settings.ollama_url else "tesseract"


def extract_receipt(data: bytes, media_type: str, categories: list[str]) -> ExtractedReceipt:
    reader = engine()
    if reader == "claude":
        return _claude(data, media_type, categories)
    text, image = _pdf_text_or_image(data) if media_type == "application/pdf" else (None, data)
    if reader == "ollama":
        return _ollama(text, image, categories)
    if text is None:
        text = _tesseract(image)
    if not text.strip():
        raise ReceiptExtractionError("No text found. Try a sharper, well-lit photo.")
    return ExtractedReceipt.model_validate(parse_receipt_text(text, date.today()))


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=120, check=True, **kwargs)
    except FileNotFoundError as e:
        raise ReceiptExtractionError(f"{cmd[0]} isn't installed in the app image. Rebuild it: docker compose up -d --build") from e
    except subprocess.TimeoutExpired as e:
        raise ReceiptExtractionError("Reading the receipt took too long. Try a smaller photo.") from e
    except subprocess.CalledProcessError as e:
        raise ReceiptExtractionError("Couldn't read this file. Try a photo instead.") from e


def _pdf_text_or_image(data: bytes) -> tuple[Optional[str], Optional[bytes]]:
    """E-receipt PDFs carry their text, which beats any OCR; scanned PDFs
    don't, so their first page is rendered to an image instead."""
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "r.pdf"
        pdf.write_bytes(data)
        text = _run(["pdftotext", "-layout", str(pdf), "-"]).stdout.decode(errors="replace")
        if text.strip():
            return text, None
        # shortcut: only the first page of a scanned PDF is read; upload long
        # scanned bills as photos.
        _run(["pdftoppm", "-png", "-r", "200", "-f", "1", "-l", "1", "-singlefile", str(pdf), str(Path(tmp) / "page")])
        return None, (Path(tmp) / "page.png").read_bytes()


def _tesseract(image: bytes) -> str:
    # psm 4: one column of text of varying sizes, which is what a receipt is.
    return _run(["tesseract", "stdin", "stdout", "--psm", "4"], input=image).stdout.decode(errors="replace")


# Ollama turns the schema into a grammar; inline the item definition so it
# doesn't depend on $ref support.
_OLLAMA_SCHEMA = ExtractedReceipt.model_json_schema()
_OLLAMA_SCHEMA["properties"]["items"]["items"] = _OLLAMA_SCHEMA.pop("$defs")["ExtractedItem"]


def _ollama(text: Optional[str], image: Optional[bytes], categories: list[str]) -> ExtractedReceipt:
    message = {"role": "user", "content": PROMPT.format(categories=", ".join(categories))}
    if text is not None:
        message["content"] += "\n\nReceipt text:\n" + text
    else:
        message["images"] = [base64.standard_b64encode(image).decode()]
    body = {
        "model": settings.ollama_model,
        "messages": [message],
        "format": _OLLAMA_SCHEMA,
        "stream": False,
        "options": {"temperature": 0},
    }
    request = urllib.request.Request(
        settings.ollama_url.rstrip("/") + "/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        # A Pi can take minutes per receipt; this runs in the background.
        with urllib.request.urlopen(request, timeout=900) as response:
            reply = json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ReceiptExtractionError(
                f"Model {settings.ollama_model} isn't downloaded on the Ollama server. On the Pi: "
                f"docker exec shared-ollama ollama pull {settings.ollama_model}"
            ) from e
        raise ReceiptExtractionError(f"Local receipt reader error ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise ReceiptExtractionError(f"Couldn't reach Ollama at {settings.ollama_url}. Is it running?") from e
    try:
        return ExtractedReceipt.model_validate_json(reply["message"]["content"])
    except (KeyError, TypeError, ValueError) as e:
        raise ReceiptExtractionError("The local model couldn't read this receipt. Try a clearer photo.") from e


def _claude(data: bytes, media_type: str, categories: list[str]) -> ExtractedReceipt:
    source = {"type": "base64", "media_type": media_type, "data": base64.standard_b64encode(data).decode()}
    block = {"type": "document" if media_type == "application/pdf" else "image", "source": source}
    try:
        response = _client.beta.messages.parse(
            model=MODEL,
            max_tokens=16000,
            # On a safety decline, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{
                "role": "user",
                "content": [block, {"type": "text", "text": PROMPT.format(categories=", ".join(categories))}],
            }],
            output_format=ExtractedReceipt,
        )
    except TypeError as e:  # raised by the SDK when no credentials are set
        raise ReceiptExtractionError("Claude receipt reading isn't set up: add ANTHROPIC_API_KEY to .env, or set OCR_ENGINE to tesseract or ollama.") from e
    except anthropic.AuthenticationError as e:
        raise ReceiptExtractionError("Receipt scanning failed: the ANTHROPIC_API_KEY was rejected.") from e
    except anthropic.RateLimitError as e:
        raise ReceiptExtractionError("Receipt reader is busy. Try again in a minute.") from e
    except anthropic.APIConnectionError as e:
        raise ReceiptExtractionError("Couldn't reach the receipt reader. Check the internet connection.") from e
    except anthropic.APIStatusError as e:
        raise ReceiptExtractionError(f"Receipt reader error ({e.status_code}). Try again, or enter it by hand.") from e
    except ValueError as e:  # model output didn't validate against the schema
        raise ReceiptExtractionError("Couldn't read this receipt. Try a clearer photo.") from e

    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise ReceiptExtractionError("Couldn't read this receipt. Try a clearer photo.")
    return response.parsed_output
