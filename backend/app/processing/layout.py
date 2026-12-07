"""Rebuild financial tables from word positions.

Many RHP statements are laid out as aligned text without ruled lines, so table detection
returns nothing, or it merges a whole column into one cell. This module groups words into
lines by their vertical position, finds the numeric columns by the right edge of the
numbers (figures are right-aligned), and reads each column's header from the words above it.
The result has the same shape as a detected table, so extraction treats both the same way.
"""

import re

import pymupdf

from app.domain.numbers import parse_period

_DATA = re.compile(r"^\(?[-−–]?\d{1,3}(?:,\d{2,3})*(?:\.\d+)?\)?%?$|^\(?[-−–]?\d+\.\d+\)?%?$|^[-–—‐‑−]$")
_YEAR = re.compile(r"^(19|20)\d{2}$")
LINE_TOL = 3.0        # points: words whose vertical centres differ less than this share a line
COLUMN_GAP = 14.0     # points: right edges further apart than this start a new column
HEADER_LINES = 8      # how many lines above the first figure can hold column headers


def _is_data(tok: str) -> bool:
    t = tok.strip()
    return bool(_DATA.match(t)) and not _YEAR.match(t.strip("()"))


def _lines(words):
    words = sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines, current, centre = [], [], None
    for w in words:
        c = (w[1] + w[3]) / 2
        if centre is None or abs(c - centre) <= LINE_TOL:
            current.append(w)
            centre = c if centre is None else (centre + c) / 2
        else:
            lines.append(sorted(current, key=lambda x: x[0]))
            current, centre = [w], c
    if current:
        lines.append(sorted(current, key=lambda x: x[0]))
    return lines


def _columns(edges: list[float]) -> list[list[float]]:
    clusters: list[list[float]] = []
    for x in sorted(edges):
        if clusters and x - clusters[-1][-1] <= COLUMN_GAP:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    return clusters


def rebuild_table(page: pymupdf.Page) -> dict | None:
    """Return {"rows": [...], "layout": True} or None when the page holds no statement-like table."""
    lines = _lines(page.get_text("words"))
    data_lines = []
    for i, ln in enumerate(lines):
        nums = [w for w in ln if _is_data(w[4])]
        labels = [w for w in ln if not _is_data(w[4])]
        if len(nums) >= 2 and labels and labels[0][0] < nums[0][0]:
            data_lines.append(i)
    if len(data_lines) < 4:
        return None

    edges = [w[2] for i in data_lines for w in lines[i] if _is_data(w[4])]
    clusters = [c for c in _columns(edges) if len(c) >= max(3, len(data_lines) // 4)]
    if len(clusters) < 2:
        return None
    cols = [(min(c), max(c)) for c in clusters]

    def col_of(x1: float) -> int | None:
        best = min(range(len(cols)), key=lambda j: abs(x1 - (cols[j][0] + cols[j][1]) / 2))
        lo, hi = cols[best]
        return best if lo - COLUMN_GAP <= x1 <= hi + COLUMN_GAP else None

    first_col_left = min(w[0] for i in data_lines for w in lines[i] if _is_data(w[4]) and col_of(w[2]) == 0)

    # Column headers: words above the first figure that sit over each column.
    first = data_lines[0]
    headers = [[] for _ in cols]
    widths = [max(60.0, hi - lo + 40.0) for lo, hi in cols]
    for ln in lines[max(0, first - HEADER_LINES): first]:
        for w in ln:
            centre = (w[0] + w[2]) / 2
            if w[2] < first_col_left - 20:
                continue
            j = min(range(len(cols)), key=lambda k: abs(centre - (cols[k][1] - widths[k] / 2)))
            if abs(centre - (cols[j][1] - widths[j] / 2)) <= widths[j]:
                headers[j].append(w[4])
    header_text = [" ".join(h) for h in headers]

    # Drop note-number columns: small whole numbers, or a header that says "Note".
    keep = []
    for j in range(len(cols)):
        toks = [w[4] for i in data_lines for w in lines[i] if _is_data(w[4]) and col_of(w[2]) == j]
        small_ints = all(re.fullmatch(r"\d{1,2}", t) for t in toks if t not in "-–—‐‑−")
        if "note" in header_text[j].lower() or small_ints:
            continue
        keep.append(j)
    if sum(1 for j in keep if parse_period(header_text[j])) < 2:
        return None

    rows = [["Particulars"] + [header_text[j] for j in keep]]
    pending = ""
    data_set = set(data_lines)
    for i, ln in enumerate(lines):
        if i < first:
            continue
        label_words = [w[4] for w in ln if not _is_data(w[4]) and w[2] < first_col_left - 2]
        label = " ".join(label_words).strip()
        if i not in data_set:
            # A label that wraps onto the next line is joined to it.
            pending = label if label else pending
            continue
        if pending and (label[:1].islower() or re.search(r"(and|of|the|or|in|on|to|for|,|-|/|&)$", pending, re.I)):
            label = f"{pending} {label}"
        pending = ""
        values = [""] * len(keep)
        for w in ln:
            if _is_data(w[4]) and w[0] >= first_col_left - 2:
                j = col_of(w[2])
                if j in keep:
                    values[keep.index(j)] = w[4]
        if label and any(values):
            rows.append([label] + values)
    return {"bbox": [], "rows": rows, "layout": True} if len(rows) >= 4 else None


def table_is_merged(table: dict) -> bool:
    """True when a cell holds a whole column of figures, so rows cannot be read from the table."""
    return any(sum(_is_data(t) for t in (c or "").split()) >= 3 for r in table.get("rows") or [] for c in r)


def figure_rows(table: dict) -> int:
    """Rows that carry two or more figures in separate cells."""
    return sum(1 for r in table.get("rows") or [] if sum(1 for c in r[1:] if _is_data((c or "").strip())) >= 2)
