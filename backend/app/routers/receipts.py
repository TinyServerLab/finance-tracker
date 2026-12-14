import logging
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.deps import get_current_user
from app.models import Category, Product, Receipt, ReceiptItem, Transaction, TxnType, User
from app.schemas import (
    DraftItem, ReceiptConfirm, ReceiptCreated, ReceiptDraft, ReceiptOut, ReceiptStatus, ReceiptUpdate,
)
from app.utils.export import receipts_to_csv
from app.utils.receipt_ocr import PRODUCT_GROUPS, ReceiptExtractionError, extract_receipt

router = APIRouter(prefix="/receipts", tags=["receipts"])
log = logging.getLogger(__name__)

# The Claude API takes images up to 5 MB; the frontend shrinks photos well
# below that before upload. PDFs (e-receipts) can be larger.
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 20 * 1024 * 1024
EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "application/pdf": ".pdf"}


def _upload_dir() -> Path:
    return Path(settings.upload_dir) / "receipts"


def _sniff(data: bytes) -> Optional[str]:
    """File type from its first bytes; the browser's Content-Type isn't trusted."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def _get_or_404(db: Session, receipt_id: int) -> Receipt:
    r = db.get(Receipt, receipt_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Receipt not found")
    return r


def _decimal(x: float) -> Decimal:
    return Decimal(str(round(x, 3)))


@router.post("", response_model=ReceiptCreated, status_code=status.HTTP_201_CREATED)
def upload_receipt(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Store the file and answer at once; the receipt is read in the
    background. A local model on a Pi can take minutes, longer than
    Cloudflare (100 s) or the browser will hold a request open. The review
    page polls /status until it's ready."""
    data = file.file.read(MAX_PDF_BYTES + 1)
    media_type = _sniff(data)
    if media_type is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a JPEG, PNG or WebP photo, or a PDF")
    if len(data) > (MAX_PDF_BYTES if media_type == "application/pdf" else MAX_IMAGE_BYTES):
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File is too large")

    name = f"{uuid4().hex}{EXTENSIONS[media_type]}"
    _upload_dir().mkdir(parents=True, exist_ok=True)
    (_upload_dir() / name).write_bytes(data)

    receipt = Receipt(user_id=current_user.id, status="processing", image_path=name, media_type=media_type)
    db.add(receipt)
    db.commit()
    background.add_task(_read_receipt, receipt.id)
    return ReceiptCreated(id=receipt.id)


# shortcut: a receipt that's mid-read when the app restarts stays "processing",
# and one left without Save or Discard stays forever; both show under
# "Waiting for review" on the Receipts page, where they can be discarded.
def _read_receipt(receipt_id: int) -> None:
    """Background job: run the OCR engine and turn the receipt into a draft
    (or a failure with a message the user can read)."""
    with SessionLocal() as db:
        r = db.get(Receipt, receipt_id)
        if r is None:
            return
        path, media_type = _upload_dir() / r.image_path, r.media_type
        categories = [c.name for c in db.query(Category.name).filter(Category.type == TxnType.expense).order_by(Category.name)]

    # No database session is held during the (possibly minutes-long) read.
    error, extracted = None, None
    try:
        extracted = extract_receipt(path.read_bytes(), media_type, categories)
    except ReceiptExtractionError as e:
        error = str(e)
    except Exception:
        log.exception("Reading receipt %s failed", receipt_id)
        error = "Something went wrong reading this receipt. Try again, or enter it by hand."

    with SessionLocal() as db:
        r = db.get(Receipt, receipt_id)
        if r is None or r.status != "processing":  # discarded meanwhile
            return
        if extracted is None:
            r.status, r.error = "failed", error
        else:
            try:
                receipt_date = date.fromisoformat(extracted.receipt_date) if extracted.receipt_date else None
            except ValueError:
                receipt_date = None
            r.status = "draft"
            r.merchant = extracted.merchant[:150]
            r.receipt_date = receipt_date
            r.total = _decimal(extracted.total)
            r.extracted = extracted.model_dump()
        db.commit()


@router.get("/{receipt_id}/status", response_model=ReceiptStatus)
def receipt_status(receipt_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return _get_or_404(db, receipt_id)


def _match_product(db: Session, raw_name: str, product_name: str) -> Optional[Product]:
    """A product this line was confirmed as before (same printed text), else
    one with the same clean name."""
    previous = (
        db.query(Product)
        .join(ReceiptItem, ReceiptItem.product_id == Product.id)
        .filter(func.lower(ReceiptItem.raw_name) == raw_name.lower())
        .order_by(ReceiptItem.id.desc())
        .first()
    )
    return previous or db.query(Product).filter(func.lower(Product.name) == product_name.lower()).first()


_NOT_A_DRAFT = {"processing": "Still reading this receipt", "confirmed": "This receipt has already been saved"}


@router.get("/{receipt_id}/draft", response_model=ReceiptDraft)
def get_draft(receipt_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    r = _get_or_404(db, receipt_id)
    if r.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, _NOT_A_DRAFT.get(r.status, r.error or "Not ready"))
    extracted = r.extracted or {}

    items = []
    for it in extracted.get("items", []):
        product = _match_product(db, it["raw_name"], it["product_name"])
        # Only reuse a product measured in the same unit, or pack sizes would be wrong.
        if product and product.base_unit != it["base_unit"]:
            product = None
        items.append(DraftItem(
            raw_name=it["raw_name"],
            product_id=product.id if product else None,
            product_name=product.name if product else it["product_name"],
            product_group=product.product_group if product else it["product_group"],
            base_unit=it["base_unit"],
            pack_size=_decimal(it["pack_size"]),
            quantity=_decimal(it["quantity"]),
            line_total=_decimal(it["line_total"]),
        ))

    category = None
    if extracted.get("category"):
        category = (
            db.query(Category)
            .filter(Category.type == TxnType.expense, func.lower(Category.name) == extracted["category"].lower())
            .first()
        )

    duplicates = []
    if r.total and r.receipt_date:
        duplicates = (
            db.query(Transaction)
            .outerjoin(Receipt, Receipt.transaction_id == Transaction.id)
            .filter(
                Receipt.id.is_(None),
                Transaction.type == TxnType.expense,
                Transaction.amount == r.total,
                Transaction.txn_date.between(r.receipt_date - timedelta(days=1), r.receipt_date + timedelta(days=1)),
            )
            .order_by(Transaction.txn_date.desc())
            .limit(5)
            .all()
        )

    merchants = [
        m for (m,) in db.query(Receipt.merchant)
        .filter(Receipt.status == "confirmed", Receipt.merchant != "")
        .distinct().order_by(Receipt.merchant).all()
    ]

    return ReceiptDraft(
        id=r.id,
        merchant=r.merchant,
        receipt_date=r.receipt_date,
        total=r.total,
        media_type=r.media_type,
        category_id=category.id if category else None,
        items=items,
        possible_duplicates=duplicates,
        known_merchants=merchants,
        product_groups=PRODUCT_GROUPS,
    )


@router.post("/{receipt_id}/confirm", response_model=ReceiptOut)
def confirm_receipt(
    receipt_id: int,
    body: ReceiptConfirm,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save a reviewed draft: the expense (new, or one already entered),
    and each line linked to its product for price tracking. All or nothing."""
    r = _get_or_404(db, receipt_id)
    if r.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, _NOT_A_DRAFT.get(r.status, r.error or "Not ready"))

    if body.link_transaction_id is not None:
        txn = db.get(Transaction, body.link_transaction_id)
        if not txn:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction to link not found")
        if db.query(Receipt).filter(Receipt.transaction_id == txn.id).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "That transaction already has a receipt attached")
    else:
        txn = Transaction(**body.transaction.model_dump(), user_id=current_user.id)
        db.add(txn)
        db.flush()

    r.transaction_id = txn.id
    r.status = "confirmed"
    r.merchant = body.merchant
    r.receipt_date = body.receipt_date
    r.total = txn.amount
    r.tax_section = body.tax_section

    products: dict[str, Product] = {}
    for it in body.items:
        key = it.product_name.strip().lower()
        product = products.get(key) or db.query(Product).filter(func.lower(Product.name) == key).first()
        if product is None:
            product = Product(name=it.product_name.strip(), base_unit=it.base_unit, product_group=it.product_group)
            db.add(product)
        elif product.base_unit != it.base_unit:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f'"{product.name}" is tracked per {product.base_unit}. Use that unit or a different product name.',
            )
        products[key] = product
        r.items.append(ReceiptItem(
            product=product, raw_name=it.raw_name, quantity=it.quantity,
            pack_size=it.pack_size, line_total=it.line_total,
        ))

    db.commit()
    db.refresh(r)
    return r


@router.get("", response_model=list[ReceiptOut])
def list_receipts(
    start: Optional[date] = None,
    end: Optional[date] = None,
    tax_section: Optional[str] = Query(None, description='A section, or "any" for every tax-tagged receipt'),
    pending: bool = Query(False, description="Receipts still being read, waiting for review, or failed"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if pending:
        return db.query(Receipt).filter(Receipt.status != "confirmed").order_by(Receipt.id.desc()).all()
    return _query_receipts(db, start, end, tax_section).all()


def _query_receipts(db: Session, start: Optional[date], end: Optional[date], tax_section: Optional[str]):
    q = db.query(Receipt).filter(Receipt.status == "confirmed")
    if start:
        q = q.filter(Receipt.receipt_date >= start)
    if end:
        q = q.filter(Receipt.receipt_date <= end)
    if tax_section == "any":
        q = q.filter(Receipt.tax_section.isnot(None))
    elif tax_section:
        q = q.filter(Receipt.tax_section == tax_section)
    return q.order_by(Receipt.receipt_date.desc(), Receipt.id.desc())


@router.get("/tax-export")
def export_tax_receipts(
    start: date,
    end: date,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """CSV of tax-tagged receipts in a period (e.g. one financial year)."""
    buf = receipts_to_csv(_query_receipts(db, start, end, "any").all())
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="tax_receipts_{start}_to_{end}.csv"'},
    )


@router.patch("/{receipt_id}", response_model=ReceiptOut)
def update_receipt(receipt_id: int, body: ReceiptUpdate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    r = _get_or_404(db, receipt_id)
    r.tax_section = body.tax_section
    db.commit()
    db.refresh(r)
    return r


@router.get("/{receipt_id}/file")
def receipt_file(receipt_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    r = _get_or_404(db, receipt_id)
    path = _upload_dir() / r.image_path
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Receipt file is missing")
    return FileResponse(path, media_type=r.media_type, filename=f"receipt_{r.id}{path.suffix}")


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_receipt(receipt_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Removes the receipt, its items (and so their price history) and the
    file. The linked transaction is kept."""
    r = _get_or_404(db, receipt_id)
    name = r.image_path
    db.delete(r)
    db.commit()
    (_upload_dir() / name).unlink(missing_ok=True)
