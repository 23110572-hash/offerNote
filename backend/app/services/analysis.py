"""Analysis pipeline: reconcile -> calculate -> policy checks -> exceptions.

The whole pipeline is deterministic and cheap, so it reruns after every change
(extraction, correction, conflict resolution, policy or exposure update). Changes to
metrics and policy results are recorded in the audit trail; IC notes and reports built
from older data become "stale" via the data fingerprint.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app import audit
from database.connection import utcnow
from app.domain import exceptions_engine, policy as policy_engine
from app.domain.calc import Inputs, compute
from app.domain.reconcile import Group, apply_selection, reconcile
from database.models import (
    CalculatedMetric,
    CapitalExposure,
    ComplianceTest,
    ExceptionItem,
    ExtractedFact,
    InvestmentPolicy,
    IpoWorkspace,
    User,
)


@dataclass
class AnalysisResult:
    fingerprint: str
    conclusion: str
    conclusion_text: str
    metrics_changed: list[dict] = field(default_factory=list)
    tests_changed: list[dict] = field(default_factory=list)
    open_exceptions: int = 0
    critical_exceptions: int = 0


def load_facts(db: Session, workspace_id: str) -> list[ExtractedFact]:
    return list(db.scalars(
        select(ExtractedFact).options(selectinload(ExtractedFact.document))
        .where(ExtractedFact.workspace_id == workspace_id, ExtractedFact.is_current.is_(True))
    ))


def active_policy(db: Session) -> InvestmentPolicy | None:
    return db.scalar(select(InvestmentPolicy).where(InvestmentPolicy.status == "active"))


def current_groups(db: Session, workspace_id: str) -> tuple[list[ExtractedFact], dict[tuple[str, str], Group]]:
    facts = load_facts(db, workspace_id)
    return facts, reconcile(facts)


def _fingerprint(groups: dict, policy: InvestmentPolicy | None, exposures: list[CapitalExposure]) -> str:
    data = {
        "facts": sorted(
            [k[0], k[1], g.selected.id, g.selected.version, str(g.selected.value_num), g.selected.value_text,
             json.dumps(g.selected.value_json, sort_keys=True, default=str)]
            for k, g in groups.items() if g.selected is not None),
        "conflicts": sorted(f"{k[0]}|{k[1]}" for k, g in groups.items() if g.conflict),
        "policy": policy.id if policy else None,
        "exposures": sorted(e.id for e in exposures),
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def run_analysis(db: Session, ws: IpoWorkspace, actor: User | None, request: Request | None = None,
                 trigger: str = "manual") -> AnalysisResult:
    db.flush()  # make pending changes (policy activation, exposure edits, reviews) visible to the queries below
    now = utcnow()
    facts, groups = current_groups(db, ws.id)
    apply_selection(facts, groups)
    inputs = Inputs(groups)
    metrics = compute(inputs)

    policy = active_policy(db)
    exposures = list(db.scalars(select(CapitalExposure).where(CapitalExposure.is_current.is_(True))))
    tests = policy_engine.evaluate(policy.rules, inputs, metrics, exposures, ws.issue_type.value, date.today()) if policy else []
    conclusion, conclusion_text = policy_engine.overall_conclusion(tests, policy is not None)
    found = exceptions_engine.detect(groups, inputs.fiscal_years(), ws.issue_type.value, metrics, tests, policy is not None, now)

    # ---- metric diff (impact propagation) and replacement
    old_metrics = {(m.metric_key, m.period): m for m in db.scalars(select(CalculatedMetric).where(CalculatedMetric.workspace_id == ws.id))}
    changed = []
    for m in metrics:
        old = old_metrics.get((m.key, m.period))
        if old is None or old.value != m.value or old.status != m.status:
            if old is not None:
                changed.append({"metric": m.key, "label": m.label, "period": m.period,
                                "before": None if old.value is None else str(old.value), "after": None if m.value is None else str(m.value),
                                "before_status": old.status, "after_status": m.status})
    db.execute(delete(CalculatedMetric).where(CalculatedMetric.workspace_id == ws.id))
    for m in metrics:
        db.add(CalculatedMetric(workspace_id=ws.id, metric_key=m.key, label=m.label, category=m.category, period=m.period,
                                value=m.value, unit=m.unit, status=m.status, formula=m.formula, inputs=m.inputs,
                                message=m.message, computed_at=now))

    # ---- compliance tests
    old_tests = {t.rule_id: t for t in db.scalars(select(ComplianceTest).where(ComplianceTest.workspace_id == ws.id))}
    tests_changed = [{"rule_id": t.rule_id, "title": t.title, "before": old_tests[t.rule_id].status, "after": t.status}
                     for t in tests if t.rule_id in old_tests and old_tests[t.rule_id].status != t.status]
    db.execute(delete(ComplianceTest).where(ComplianceTest.workspace_id == ws.id))
    for t in tests:
        db.add(ComplianceTest(workspace_id=ws.id, policy_id=policy.id, rule_id=t.rule_id, title=t.title, clause=t.clause,
                              threshold=t.threshold, actual=t.actual, status=t.status, evidence=t.evidence,
                              message=t.message, utilisation=t.utilisation, computed_at=now))

    # ---- exceptions: upsert by fingerprint; clear those no longer present
    existing = {e.fingerprint: e for e in db.scalars(select(ExceptionItem).where(ExceptionItem.workspace_id == ws.id))}
    seen = set()
    for f in found:
        fp = f.fingerprint
        seen.add(fp)
        e = existing.get(fp)
        if e is None:
            db.add(ExceptionItem(workspace_id=ws.id, fingerprint=fp, kind=f.kind, severity=f.severity, field_key=f.field_key,
                                 period=f.period, title=f.title, message=f.message, details=f.details, last_seen_at=now))
        else:
            e.title, e.message, e.details, e.severity, e.last_seen_at = f.title, f.message, f.details, f.severity, now
            if e.status == "cleared":
                e.status, e.resolution, e.resolved_by, e.resolved_at = "open", None, None, None
    for fp, e in existing.items():
        if fp not in seen and e.status == "open":
            e.status, e.resolved_at = "cleared", now
            e.resolution = {"action": "cleared", "rationale": "Condition no longer present after re-analysis"}

    fingerprint = _fingerprint(groups, policy, exposures)
    ws.analysis_fingerprint, ws.analysed_at, ws.policy_id = fingerprint, now, policy.id if policy else None
    db.flush()

    open_items = [f for f in found if existing.get(f.fingerprint) is None or existing[f.fingerprint].status != "resolved"]
    result = AnalysisResult(fingerprint, conclusion, conclusion_text, changed, tests_changed,
                            open_exceptions=len(open_items),
                            critical_exceptions=sum(1 for f in open_items if f.severity == "critical"))
    if changed or tests_changed or trigger == "manual":
        after = {"trigger": trigger, "conclusion": conclusion, "metrics_changed": len(changed),
                 "policy_results_changed": len(tests_changed)}
        if changed:
            after["metric_changes"] = [f"{c['label']} {c['period']}: {c['before']} -> {c['after']}" for c in changed[:30]]
        if tests_changed:
            after["policy_changes"] = [f"{c['rule_id']} {c['title']}: {c['before']} -> {c['after']}" for c in tests_changed]
        audit.record(db, action="analysis_run", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id, actor=actor,
                     request=request, after=after)
    return result


def open_critical_count(db: Session, workspace_id: str) -> int:
    return len(db.scalars(select(ExceptionItem.id).where(
        ExceptionItem.workspace_id == workspace_id, ExceptionItem.status == "open",
        ExceptionItem.severity == "critical")).all())
