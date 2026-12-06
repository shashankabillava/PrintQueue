from pathlib import Path
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_student
from app.config import settings
from app.database import get_db
from app.models import Document, Order, Shop, User
from app.schemas import DocumentOut
from app.services.pdf_service import validate_and_count_pdf
from app.storage import get_storage_backend


router = APIRouter(prefix="/api/documents", tags=["Documents"])


@router.post("/upload", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_pdf_document(
    file: UploadFile = File(...),
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    """Upload and validate a PDF document, returning its ID and detected page count."""
    filename = Path(file.filename or "document.pdf").name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF (.pdf) files are supported",
        )

    data = await file.read()
    page_count = validate_and_count_pdf(data, max_mb=settings.MAX_UPLOAD_MB)

    storage = get_storage_backend()
    storage_key = storage.save_bytes(data, filename)

    doc = Document(
        uploader_id=current_user.id,
        original_filename=filename[:255],
        storage_key=storage_key,
        storage_backend=settings.STORAGE_BACKEND.lower(),
        mime_type="application/pdf",
        file_size_bytes=len(data),
        page_count=page_count,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return DocumentOut.model_validate(doc)


def _authorize_document_access(db: Session, document: Document, user: User) -> None:
    """Allow access only to the uploading student or the target shop's owner."""
    if document.uploader_id == user.id:
        return
    if user.role == "shopkeeper":
        shop = db.query(Shop).filter(Shop.owner_id == user.id).first()
        if shop:
            linked_order = (
                db.query(Order)
                .filter(Order.document_id == document.id, Order.shop_id == shop.id)
                .first()
            )
            if linked_order is not None:
                return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You are not authorized to access this document",
    )


@router.get("/{document_id}/download")
def download_or_preview_document(
    document_id: int,
    inline: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Securely download or preview a PDF document (authorized student or shopkeeper only)."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    _authorize_document_access(db, doc, current_user)

    storage = get_storage_backend()
    try:
        file_bytes = storage.read_bytes(doc.storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored PDF file is missing",
        ) from exc

    disposition = "inline" if inline else "attachment"
    safe_name = doc.original_filename.replace('"', "")
    return Response(
        content=file_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{safe_name}"'},
    )
