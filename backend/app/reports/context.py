"""Collects everything the reports need from the database, after a fresh analysis run."""

from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import fields as fd
from app.domain.calc import Inputs
from app.domain.numbers import format_value, period_label, period_sort_key
from app.domain.policy import overall_conclusion
from app.domain.reconcile import Group
from database.models import (
    CONFIDENTIALITY_RANK,
    CalculatedMetric,
    ComplianceTest,
    Confidentiality,
    Document,
    ExceptionItem,
    ExtractedFact,
    InvestmentPolicy,
    IpoWorkspace,
)
from app.services.analysis import current_groups


@dataclass
class ReportContext:
    ws: IpoWorkspace
    facts: list[ExtractedFact]
    groups: dict[tuple[str, str], Group]
    inputs: Inputs
    metrics: list[CalculatedMetric]
    tests: list[ComplianceTest]
    exceptions: list[ExceptionItem]
    documents: list[Document]
    policy: InvestmentPolicy | None
    fingerprint: str
    conclusion: str
    conclusion_text: str

    @property
    def fiscal_years(self) -> list[str]:
        return self.inputs.fiscal_years()

    def fact(self, key: str, period: str = "") -> ExtractedFact | None:
        g = self.groups.get((key, period))
        return g.selected if g else None

    def metric(self, key: str, period: str = "") -> CalculatedMetric | None:
        return next((m for m in self.metrics if m.metric_key == key and m.period == period), None)

    def metric_latest(self, key: str) -> CalculatedMetric | None:
        ms = [m for m in self.metrics if m.metric_key == key]
        return max(ms, key=lambda m: period_sort_key(m.period)) if ms else None

    @property
    def confidentiality(self) -> Confidentiality:
        levels = [f.document.confidentiality for f in self.facts if f.selected and f.document]
        return max(levels, key=lambda c: CONFIDENTIALITY_RANK[c], default=Confidentiality.internal)


def source_of(f: ExtractedFact | None) -> str:
    if f is None:
        return ""
    if f.document is None:
        return "Analyst input" + (" (reviewer validated)" if f.status.value == "validated" else "")
    return f"{f.document.file_name}, p.{f.page_number}" if f.page_number else f.document.file_name


def display_fact(f: ExtractedFact | None) -> str:
    if f is None:
        return "Not available"
    unit = fd.BY_KEY[f.field_key].unit
    if unit in fd.NUMERIC_UNITS:
        return format_value(f.value_num, unit)
    if unit == "json":
        return f"{len(f.value_json or [])} items"
    return f.value_text or f.raw_value or "Not available"


def display_metric(m: CalculatedMetric | None) -> str:
    if m is None:
        return "Not available"
    if m.status == "ok" and m.value is not None:
        return format_value(m.value, m.unit)
    return {"not_meaningful": "Not meaningful", "not_applicable": "Not applicable",
            "unavailable": "Unavailable", "error": "Cannot compute"}.get(m.status, m.status)


def json_items(f: ExtractedFact | None) -> list[str]:
    if f is None or not f.value_json:
        return []
    items = []
    for it in f.value_json:
        if isinstance(it, dict):
            items.append("; ".join(f"{k}: {v}" for k, v in it.items() if k != "page"))
        else:
            items.append(str(it))
    return items


def load_context(db: Session, ws: IpoWorkspace) -> ReportContext:
    facts, groups = current_groups(db, ws.id)
    metrics = list(db.scalars(select(CalculatedMetric).where(CalculatedMetric.workspace_id == ws.id)))
    tests = list(db.scalars(select(ComplianceTest).where(ComplianceTest.workspace_id == ws.id).order_by(ComplianceTest.rule_id)))
    exceptions = list(db.scalars(select(ExceptionItem).where(ExceptionItem.workspace_id == ws.id)
                                 .order_by(ExceptionItem.status, ExceptionItem.severity, ExceptionItem.created_at)))
    documents = list(db.scalars(select(Document).where(Document.workspace_id == ws.id).order_by(Document.ingested_at)))
    policy = db.get(InvestmentPolicy, ws.policy_id) if ws.policy_id else None
    conclusion, text = overall_conclusion(tests, policy is not None and policy.status == "active")
    return ReportContext(ws, facts, groups, Inputs(groups), metrics, tests, exceptions, documents, policy,
                         ws.analysis_fingerprint or "", conclusion, text)


__all__ = ["ReportContext", "load_context", "source_of", "display_fact", "display_metric", "json_items",
           "period_label", "Decimal"]
