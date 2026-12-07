"""Page-level document parsing.

For each page:
- digital text  -> PyMuPDF text, plus table detection (PyMuPDF find_tables)
- scanned page  -> rendered to PNG and sent to Google Vision OCR (if configured),
                   otherwise marked pending_ocr so it is never silently treated as empty
Pages are processed in bounded batches so a 500+ page RHP never sits in memory at once.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.config import get_settings
from app.processing.layout import figure_rows, rebuild_table, table_is_merged
from database.models import TextSource
from app.processing.ocr import OcrResult, OcrUnavailable, ocr_image

# PyMuPDF 2.x can load an ONNX layout model (~150 MB RAM) inside find_tables().
# Disabled to stay within Render Free's memory limit.
pymupdf.use_layout(False)

MAX_TABLE_ROWS = 200
MAX_TABLES_PER_PAGE = 10

OcrFn = Callable[[bytes], OcrResult]


@dataclass
class PageResult:
    page_number: int
    text_source: TextSource
    text: str = ""
    tables: list[dict] = field(default_factory=list)
    ocr_confidence: float | None = None
    width: float | None = None
    height: float | None = None


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_SHEET_ROWS = 2000


def page_count(path: Path, content_type: str) -> int:
    """PDF pages; images count as one page; each Excel sheet is a page; a Word file is one page."""
    if content_type == "application/pdf":
        with pymupdf.open(path) as doc:
            return doc.page_count
    if content_type.startswith("image/") or content_type == DOCX:
        return 1
    if content_type == XLSX:
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            return len(wb.sheetnames)
        finally:
            wb.close()
    return 0


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_xlsx(path: Path, first: int, last: int) -> list[PageResult]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    results = []
    try:
        for number, name in enumerate(wb.sheetnames, start=1):
            if not first <= number <= last:
                continue
            rows = []
            for row in wb[name].iter_rows(values_only=True):
                cells = [_cell_text(v) for v in row]
                if any(cells):
                    rows.append(cells)
                if len(rows) >= MAX_SHEET_ROWS:
                    break
            width = max((len(r) for r in rows), default=0)
            rows = [r + [""] * (width - len(r)) for r in rows]
            text = f"Sheet: {name}\n" + "\n".join(" | ".join(c for c in r if c) for r in rows)
            results.append(PageResult(number, TextSource.digital, text=text,
                                      tables=[{"bbox": [], "rows": rows, "sheet": name}] if len(rows) >= 2 else []))
    finally:
        wb.close()
    return results


def parse_docx(path: Path) -> list[PageResult]:
    from docx import Document as DocxDocument

    doc = DocxDocument(str(path))
    text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    tables = []
    for t in doc.tables[:50]:
        rows = [[c.text.strip() for c in r.cells] for r in t.rows[:MAX_TABLE_ROWS]]
        if len(rows) >= 2:
            tables.append({"bbox": [], "rows": rows})
    return [PageResult(1, TextSource.digital, text=text, tables=tables)]


def _extract_tables(page: pymupdf.Page) -> list[dict]:
    tables = []
    try:
        found = page.find_tables()
    except Exception:  # table detection failure must not lose the page text
        return tables
    for t in found.tables[:MAX_TABLES_PER_PAGE]:
        rows = [[(c or "").strip() for c in row] for row in t.extract()[:MAX_TABLE_ROWS]]
        if len(rows) >= 2:
            tables.append({"bbox": [round(v, 1) for v in t.bbox], "rows": rows})
    return tables


def _run_ocr(png: bytes, ocr: OcrFn | None, errors: list[str] | None = None) -> tuple[TextSource, str, float | None]:
    """A failed OCR call leaves the page flagged as pending_ocr; it never fails the whole document."""
    if ocr is None:
        return TextSource.pending_ocr, "", None
    try:
        result = ocr(png)
    except OcrUnavailable:
        return TextSource.pending_ocr, "", None
    except Exception as exc:  # network / quota / permission errors from the OCR provider
        if errors is not None:
            errors.append(str(exc)[:300])
        return TextSource.pending_ocr, "", None
    return TextSource.ocr, result.text, result.confidence


def default_ocr() -> OcrFn | None:
    return ocr_image if get_settings().ocr_enabled else None


def parse_pdf_pages(path: Path, first: int, last: int, ocr: OcrFn | None, errors: list[str] | None = None) -> list[PageResult]:
    """Parse 1-based pages first..last inclusive. OCR failures are appended to `errors`."""
    settings = get_settings()
    results = []
    with pymupdf.open(path) as doc:
        for number in range(first, min(last, doc.page_count) + 1):
            page = doc[number - 1]
            text = page.get_text("text").strip()
            res = PageResult(number, TextSource.digital, width=page.rect.width, height=page.rect.height)
            if len(text) >= settings.digital_text_min_chars:
                res.text = text
                tables = [t for t in _extract_tables(page) if not table_is_merged(t)]
                if not any(figure_rows(t) >= 3 for t in tables):
                    # Statements laid out as aligned text: rebuild rows and columns from word positions.
                    rebuilt = rebuild_table(page)
                    if rebuilt:
                        tables.append(rebuilt)
                res.tables = tables
            elif page.get_images(full=False) or text:
                pix = page.get_pixmap(dpi=settings.ocr_dpi)
                res.text_source, ocr_text, res.ocr_confidence = _run_ocr(pix.tobytes("png"), ocr, errors)
                del pix
                res.text = ocr_text or text  # keep any embedded fragments if OCR is pending
            else:
                res.text_source = TextSource.none
            results.append(res)
    return results


def parse_image(path: Path, ocr: OcrFn | None, errors: list[str] | None = None) -> list[PageResult]:
    data = path.read_bytes()
    source, text, conf = _run_ocr(data, ocr, errors)
    return [PageResult(1, source, text=text, ocr_confidence=conf)]
