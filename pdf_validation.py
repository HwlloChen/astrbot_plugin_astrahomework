"""Upload validation independent of AstrBot; PyMuPDF is imported only when needed."""

MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_PAGES = 80
MAX_PAGE_PIXELS = 12_000_000


def validate_pdf(path):
    """Reject non-PDF, encrypted, oversized, or pathological documents before queuing."""
    if not 0 < path.stat().st_size <= MAX_PDF_BYTES:
        raise ValueError("PDF size must be between 1 and 30 MiB")
    with path.open("rb") as source:
        if source.read(5) != b"%PDF-":
            raise ValueError("Invalid PDF signature")
    import fitz

    with fitz.open(path) as document:
        if document.needs_pass or not 1 <= document.page_count <= MAX_PAGES:
            raise ValueError("PDF must be unencrypted and contain 1 to 80 pages")
        for page in document:
            if not 0 < page.rect.width * page.rect.height <= MAX_PAGE_PIXELS:
                raise ValueError("PDF page dimensions are too large")
