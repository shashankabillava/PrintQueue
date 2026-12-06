import io
from fastapi import HTTPException, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError


def validate_and_count_pdf(data: bytes, max_mb: int = 25) -> int:
    """Validate uploaded bytes as a readable PDF and return its page count."""
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")

    max_bytes = max_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"PDF exceeds maximum allowed size of {max_mb} MB",
        )

    if not data.lstrip()[:8].startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only valid PDF documents are accepted",
        )

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password-protected PDFs cannot be printed automatically. Please remove the password first.",
            )
        page_count = len(reader.pages)
    except HTTPException:
        raise
    except (PdfReadError, Exception) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not read PDF file. It may be corrupted.",
        ) from exc

    if page_count < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PDF has zero pages")
    return page_count


def parse_page_range(page_range: str, total_pages: int) -> tuple[str, int]:
    """Parse and validate a page range string like 'all' or '1-4, 7'. Returns (normalized, count)."""
    cleaned = (page_range or "all").strip().lower()
    if cleaned in ("", "all"):
        return "all", total_pages

    selected: set[int] = set()
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if not parts:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid page range")

    for part in parts:
        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid page range segment: '{part}'",
                )
            start, end = int(bounds[0]), int(bounds[1])
            if start < 1 or end > total_pages or start > end:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Page range '{part}' is out of bounds (1-{total_pages})",
                )
            selected.update(range(start, end + 1))
        else:
            if not part.isdigit():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid page number: '{part}'",
                )
            page_num = int(part)
            if page_num < 1 or page_num > total_pages:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Page {page_num} is out of bounds (1-{total_pages})",
                )
            selected.add(page_num)

    if not selected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No pages selected")

    return cleaned, len(selected)
