"""Source reconciliation.

For each field and period, candidates are compared on the same basis and unit.
- A reviewer-validated value always wins (it is a recorded human decision).
- Otherwise, if all usable candidates agree (within rounding tolerance), the one from the
  highest source in the official hierarchy is selected.
- If candidates disagree, nothing is selected: a conflict exception is raised and the
  hierarchy's preferred value is only shown as a suggestion.
Previous notes are never used as factual evidence.
"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.fields import BY_KEY, NUMERIC_UNITS
from database.models import DocumentType, ExtractedFact, FactMethod, FactStatus

# Official hierarchy (UC2 Task 3): RHP, then exchange/issuer/lead-manager filings, the anchor
# filing, the Investment Policy, approved public snapshots, and finally previous notes.
SOURCE_RANK = {
    DocumentType.rhp: 1,
    DocumentType.exchange_issue_info: 2,
    DocumentType.price_band_ad: 2,
    DocumentType.rating_rationale: 2,
    DocumentType.anchor_allocation: 3,
    DocumentType.investment_policy: 4,
    DocumentType.exposure_summary: 4,
    DocumentType.market_snapshot: 5,
    DocumentType.other: 5,
    DocumentType.output_template: 9,
    DocumentType.previous_note: 9,
}
EXCLUDED_SOURCES = {DocumentType.previous_note, DocumentType.output_template}
METHOD_RANK = {FactMethod.manual: 0, FactMethod.table: 1, FactMethod.text_rule: 2, FactMethod.llm: 3}
BASIS_RANK = {"restated_consolidated": 0, "consolidated": 1, "na": 2, "unspecified": 2, "restated_standalone": 3, "standalone": 4}
RELATIVE_TOLERANCE = Decimal("0.001")  # 0.1%: allows rounding differences between documents


def source_rank(f: ExtractedFact) -> int:
    if f.document is None:
        return 0  # analyst input (bank-internal fields)
    return SOURCE_RANK.get(f.document.doc_type, 5)


def has_value(f: ExtractedFact) -> bool:
    unit = BY_KEY[f.field_key].unit if f.field_key in BY_KEY else f.unit
    if unit in NUMERIC_UNITS:
        return f.value_num is not None
    if unit == "json":
        return bool(f.value_json)
    return bool((f.value_text or "").strip())


def same_value(a: ExtractedFact, b: ExtractedFact) -> bool:
    unit = BY_KEY[a.field_key].unit
    if unit in NUMERIC_UNITS:
        x, y = a.value_num, b.value_num
        if x == y:
            return True
        scale = max(abs(x), abs(y))
        return scale != 0 and abs(x - y) / scale <= RELATIVE_TOLERANCE
    if unit == "json":
        return json.dumps(a.value_json, sort_keys=True) == json.dumps(b.value_json, sort_keys=True)
    norm = lambda s: re.sub(r"[\s.,;]+", " ", (s or "").lower()).strip()  # noqa: E731
    return norm(a.value_text) == norm(b.value_text)


def preference(f: ExtractedFact) -> tuple:
    return (source_rank(f), METHOD_RANK[f.method], -f.confidence, f.page_number or 0)


@dataclass
class Group:
    field_key: str
    period: str
    candidates: list[ExtractedFact]
    selected: ExtractedFact | None = None
    conflict: bool = False
    clusters: list[list[ExtractedFact]] = field(default_factory=list)
    suggestion: ExtractedFact | None = None
    unusable: list[ExtractedFact] = field(default_factory=list)


def reconcile(facts: list[ExtractedFact]) -> dict[tuple[str, str], Group]:
    groups: dict[tuple[str, str], list[ExtractedFact]] = defaultdict(list)
    for f in facts:
        if not f.is_current or f.status in (FactStatus.rejected, FactStatus.superseded):
            continue
        if f.document is not None and f.document.doc_type in EXCLUDED_SOURCES:
            continue
        if f.field_key not in BY_KEY:
            continue
        groups[(f.field_key, f.period)].append(f)

    result: dict[tuple[str, str], Group] = {}
    for key, cands in groups.items():
        g = Group(key[0], key[1], cands)
        result[key] = g
        validated = [f for f in cands if f.status == FactStatus.validated and has_value(f)]
        if validated:
            g.selected = max(validated, key=lambda f: (f.created_at, f.version))
            continue
        usable = [f for f in cands if has_value(f)]
        g.unusable = [f for f in cands if not has_value(f)]
        if not usable:
            continue
        best_basis = min(BASIS_RANK.get(f.basis, 2) for f in usable)
        usable = [f for f in usable if BASIS_RANK.get(f.basis, 2) == best_basis]
        clusters: list[list[ExtractedFact]] = []
        for f in sorted(usable, key=preference):
            for c in clusters:
                if same_value(c[0], f):
                    c.append(f)
                    break
            else:
                clusters.append([f])
        g.clusters = clusters
        if len(clusters) == 1 or BY_KEY[g.field_key].unit == "json":
            g.selected = min(clusters[0], key=preference)
        else:
            g.conflict = True
            g.suggestion = min((c[0] for c in clusters), key=preference)
    return result


def apply_selection(facts: list[ExtractedFact], groups: dict[tuple[str, str], Group]) -> None:
    chosen = {g.selected.id for g in groups.values() if g.selected is not None}
    for f in facts:
        f.selected = f.id in chosen
