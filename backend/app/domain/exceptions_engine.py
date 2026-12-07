"""Exception detection: missing fields, conflicts, stale market data, low confidence,
unsupported calculations, policy breaches / uncertainty, and financial cross-checks.

Each exception has a stable fingerprint so that reviewer resolutions survive re-analysis;
exceptions whose condition disappears are marked "cleared" rather than deleted.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain import fields as fd
from app.domain.calc import REVIEW_THRESHOLD, MetricResult
from app.domain.numbers import format_value, period_label
from app.domain.policy import TestResult
from app.domain.reconcile import Group, source_rank
from database.models import ExtractedFact, FactStatus

MARKET_DATA_MAX_AGE = timedelta(hours=24)
KEY_METRICS = {"market_cap_post_upper_cr", "pe_eps_x", "free_float_post_pct", "bank_holding_post_pct",
               "proposed_amount_cr", "ebitda_margin_pct", "pat_margin_pct", "roe_pct", "debt_to_equity_x"}


@dataclass
class Found:
    kind: str
    severity: str
    title: str
    message: str
    field_key: str | None = None
    period: str | None = None
    details: dict = field(default_factory=dict)
    key_extra: str = ""

    @property
    def fingerprint(self) -> str:
        raw = f"{self.kind}|{self.field_key}|{self.period}|{self.key_extra}"
        return hashlib.sha256(raw.encode()).hexdigest()


def _src(f: ExtractedFact) -> str:
    return f"{f.document.file_name} p.{f.page_number}" if f.document else "Analyst input"


def _candidate(f: ExtractedFact) -> dict:
    unit = fd.BY_KEY[f.field_key].unit
    shown = format_value(f.value_num, unit) if unit in fd.NUMERIC_UNITS else (f.value_text or f.raw_value)
    return {"fact_id": f.id, "value": shown, "raw_value": f.raw_value, "raw_unit": f.raw_unit, "source": _src(f),
            "document_id": f.document_id, "page": f.page_number, "method": f.method.value,
            "confidence": f.confidence, "source_rank": source_rank(f), "basis": f.basis}


def detect(groups: dict[tuple[str, str], Group], fiscal_years: list[str], issue_type: str,
           metrics: list[MetricResult], tests: list[TestResult], policy_active: bool, now: datetime) -> list[Found]:
    out: list[Found] = []
    latest3 = fiscal_years[-3:]

    # ---------------------------------------------------------------- missing mandatory fields
    for f in fd.FIELDS:
        if f.mandatory == "optional" or not fd.applies(f, issue_type):
            continue
        sev = "critical" if f.mandatory == "critical" else "minor"
        periods = latest3 if f.periodic else [""]
        if f.periodic and not periods:
            out.append(Found("missing_field", sev, f"{f.label} not found for any fiscal year",
                             "No value extracted or entered. It will not be estimated.", f.key, "", key_extra="any"))
            continue
        for p in periods:
            g = groups.get((f.key, p))
            if g is None or (g.selected is None and not g.conflict and not g.unusable):
                label = f"{f.label}{' (' + period_label(p) + ')' if p else ''}"
                out.append(Found("missing_field", sev, f"Missing: {label}",
                                 f"{'Critical' if sev == 'critical' else 'Non-critical'} field not found in the uploaded "
                                 "documents. Enter it with a source reference or upload the source; it will not be estimated.",
                                 f.key, p))

    # ---------------------------------------------------------------- conflicts and unusable values
    for (key, p), g in groups.items():
        f = fd.BY_KEY[key]
        label = f"{f.label}{' (' + period_label(p) + ')' if p else ''}"
        if g.conflict:
            cands = [_candidate(c) for cluster in g.clusters for c in cluster]
            out.append(Found(
                "conflict", "critical" if f.mandatory == "critical" else "major", f"Sources disagree: {label}",
                f"{len(g.clusters)} different values found. Select the correct value with a rationale; the system does "
                "not choose silently.", key, p,
                {"candidates": cands, "suggested_fact_id": g.suggestion.id if g.suggestion else None,
                 "hierarchy": "RHP > exchange/issuer/lead-manager filings > anchor filing > policy > approved snapshots"}))
        if g.selected is None and g.unusable and not g.conflict:
            out.append(Found("low_confidence", "major", f"Value needs review: {label}",
                             "A value was found but could not be normalised (e.g. currency unit not stated). "
                             "Confirm the unit and value against the page image.", key, p,
                             {"candidates": [_candidate(c) for c in g.unusable]}))

        s = g.selected
        if s is not None and s.status != FactStatus.validated and (s.confidence < REVIEW_THRESHOLD or s.status == FactStatus.needs_review):
            out.append(Found("low_confidence", "major" if f.mandatory == "critical" else "minor",
                             f"Low-confidence extraction: {label}",
                             f"Confidence {s.confidence:.0%} via {s.method.value}. Check the value against the source page.",
                             key, p, {"candidates": [_candidate(s)]}, key_extra=s.id))

        # market data must be time-stamped and fresh
        if f.market_data and s is not None and s.document is not None:
            ts = s.document.snapshot_retrieved_at
            if ts is None:
                out.append(Found("stale_market_data", "major", f"Market data without retrieval time: {label}",
                                 "Changeable market information must come from a time-stamped snapshot.", key, p,
                                 {"document": s.document.file_name}, key_extra=s.document_id))
            elif now - ts > MARKET_DATA_MAX_AGE:
                out.append(Found("stale_market_data", "major", f"Stale market data: {label}",
                                 f"Snapshot retrieved {ts.isoformat(timespec='minutes')}, older than "
                                 f"{int(MARKET_DATA_MAX_AGE.total_seconds() // 3600)} hours.", key, p,
                                 {"document": s.document.file_name, "retrieved_at": ts.isoformat()}, key_extra=s.document_id))

    # ---------------------------------------------------------------- financial cross-checks
    def val(key: str, p: str = "") -> Decimal | None:
        g = groups.get((key, p))
        return g.selected.value_num if g and g.selected else None

    for p in fiscal_years:
        rev, oth, tot = val("revenue_from_operations", p), val("other_income", p), val("total_income", p)
        if None not in (rev, oth, tot) and tot != 0 and abs(rev + oth - tot) / abs(tot) > Decimal("0.005"):
            out.append(Found("cross_check", "major", f"Total income does not add up ({period_label(p)})",
                             f"Revenue {format_value(rev, 'inr_cr')} + other income {format_value(oth, 'inr_cr')} "
                             f"≠ total income {format_value(tot, 'inr_cr')}.", "total_income", p))
        ta, tl, nw = val("total_assets", p), val("total_liabilities", p), val("net_worth", p)
        if None not in (ta, tl, nw) and ta != 0 and abs(tl + nw - ta) / abs(ta) > Decimal("0.005"):
            out.append(Found("cross_check", "major", f"Balance sheet does not cross-foot ({period_label(p)})",
                             f"Liabilities {format_value(tl, 'inr_cr')} + equity {format_value(nw, 'inr_cr')} "
                             f"≠ total assets {format_value(ta, 'inr_cr')}.", "total_assets", p))
    lo, hi = val("price_band_low"), val("price_band_high")
    if lo is not None and hi is not None and lo > hi:
        out.append(Found("cross_check", "critical", "Price band lower exceeds upper", f"{lo} > {hi}", "price_band_low"))

    # ---------------------------------------------------------------- unsupported calculations
    for m in metrics:
        if m.status == "error" or (m.status == "unavailable" and m.key in KEY_METRICS):
            out.append(Found("unsupported_calculation", "major" if m.status == "error" else "minor",
                             f"Calculation not supported: {m.label}{' (' + period_label(m.period) + ')' if m.period else ''}",
                             m.message or m.status, m.key, m.period))

    # ---------------------------------------------------------------- policy
    if not policy_active:
        out.append(Found("policy_uncertain", "critical", "No verified Investment Policy is active",
                         "Compliance checks cannot reach a conclusion until a policy version is verified and activated.",
                         key_extra="no_policy"))
    for t in tests:
        if t.status == "fail":
            out.append(Found("policy_breach", "critical", f"Policy breach: {t.title}",
                             f"Actual {t.actual}; threshold {t.threshold}. {t.clause}", key_extra=t.rule_id,
                             details={"rule_id": t.rule_id}))
        elif t.status == "manual_review":
            out.append(Found("policy_uncertain", "major", f"Policy check needs manual review: {t.title}",
                             t.message or "Inputs missing or uncertain", key_extra=t.rule_id, details={"rule_id": t.rule_id}))
    return out
