"""Second table reader: OpenParser's PaddleOCR-VL layout model reads the table pages as images.

The section map picks the pages that hold the values we need (statements, summary financials,
ratios, the offer section, capital structure, basis for offer price, cover pages). Those pages
are sent in batches, and every table comes back as rows and columns in the same shape as the
digital tables, tagged with reader "ocr". Extraction reads both, so each figure is read twice;
reconciliation accepts values the readers agree on and raises an exception when they do not.

Batches are submitted and collected in separate short calls, so no web request waits for OCR.
"""

import re
from pathlib import Path

import pymupdf

from app.config import get_settings

OCR_SECTIONS = {"cover", "offer", "capital_structure", "basis_of_price", "summary_financials", "balance_sheet",
                "profit_loss", "cash_flow", "ratios"}
SECTION_ORDER = ["balance_sheet", "profit_loss", "cash_flow", "summary_financials", "ratios", "offer",
                 "capital_structure", "basis_of_price", "cover"]
MAX_OCR_PAGES = 120
BATCH_PAGES = 10
_FIGURE = re.compile(r"\d[\d,]*\.\d{2}")


def select_ocr_pages(sections: dict[int, str], texts: dict[int, str]) -> list[int]:
    """Pages in table-bearing sections that contain figures, statements first, capped at MAX_OCR_PAGES."""
    order = {s: i for i, s in enumerate(SECTION_ORDER)}
    chosen = [p for p, s in sections.items() if s in OCR_SECTIONS
              and (s == "cover" or len(_FIGURE.findall(texts.get(p, ""))) >= 6)]
    chosen.sort(key=lambda p: (order.get(sections[p], 99), p))
    return sorted(chosen[:MAX_OCR_PAGES])


def batches(pages: list[int]) -> list[list[int]]:
    return [pages[i: i + BATCH_PAGES] for i in range(0, len(pages), BATCH_PAGES)]


def _grid(table: dict) -> list[list[str]]:
    rows, cols = int(table.get("row_count") or 0), int(table.get("column_count") or 0)
    grid = [[""] * cols for _ in range(rows)]
    for c in table.get("cells") or []:
        r, k = c.get("row_index", 0), c.get("column_index", 0)
        if r >= rows or k >= cols:
            continue
        grid[r][k] = (c.get("text") or "").strip()
        if r < 3:  # a header cell spanning several columns labels each of them
            for extra in range(1, int(c.get("column_span") or 1)):
                if k + extra < cols and not grid[r][k + extra]:
                    grid[r][k + extra] = grid[r][k]
    return [r for r in grid if any(r)]


def _client():
    from openparser import OpenParserClient

    return OpenParserClient(api_key=get_settings().openparser_api_key, timeout_seconds=120, max_retries=2)


def submit(pdf_path: Path, pages: list[int]) -> str:
    """Send the pages as one small PDF; returns the OpenParser job id."""
    part = pymupdf.open()
    with pymupdf.open(pdf_path) as src:
        for n in pages:
            part.insert_pdf(src, from_page=n - 1, to_page=n - 1)
    content = part.tobytes()
    part.close()
    with _client() as client:
        data = dict(client.parse.async_({"ocr_model": get_settings().openparser_ocr_model},
                                        file={"filename": "pages.pdf", "content": content, "mime_type": "application/pdf"}))
    return data["id"]


def collect(job_id: str, pages: list[int]) -> dict[int, list[dict]] | None:
    """None while the job is still running; {page_number: [table, ...]} when done. Raises if it failed."""
    with _client() as client:
        job = dict(client.jobs.get(job_id))
        status = job.get("status")
        if status not in ("succeeded", "failed", "indeterminate"):
            return None
        if status != "succeeded":
            raise RuntimeError(f"OCR job {status}")
        data = dict(client.jobs.result(job_id))
    out: dict[int, list[dict]] = {}
    for el in data.get("elements") or []:
        if el.get("kind") != "table":
            continue
        local = int(((el.get("locations") or [{}])[0]).get("page_number") or 1)
        if 1 <= local <= len(pages):
            rows = _grid(el)
            if len(rows) >= 2:
                out.setdefault(pages[local - 1], []).append(
                    {"bbox": [], "rows": rows, "reader": "ocr", "confidence": (el.get("confidence") or {}).get("score")})
    return out
