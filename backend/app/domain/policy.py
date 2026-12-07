"""Configurable Investment Policy engine.

Rules are versioned JSON verified by a human before activation. Only the operators
defined here can run; rule files cannot contain code. Thresholds are rule parameters,
not application constants. Each result is pass | fail | conditional | manual_review.
A check whose inputs are missing, conflicting or low-confidence is manual_review:
the system never reaches an automated conclusion on uncertain inputs.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from app.domain.calc import HUNDRED, Inputs, MetricResult
from app.domain.numbers import format_value, is_fiscal_year, period_sort_key
from database.models import CapitalExposure

RATING_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-",
                "BB+", "BB", "BB-", "B+", "B", "B-", "C", "D"]
OUTLOOKS = ["Stable", "Positive", "Negative", "Developing", "Watch"]
EXPOSURE_CATEGORIES = {
    "overall_cme": "Overall capital market exposure",
    "ipo_annual": "Annual IPO investment limit",
    "issuer": "Single issuer limit",
    "industry_group": "Industry / group allotment limit",
}
EXPOSURE_MAX_AGE_DAYS = 31

CLAUSE_TBC = "To be verified against the policy extract"

DEFAULT_RULES: list[dict] = [
    {"id": "R1", "title": "Minimum credit rating", "clause": CLAUSE_TBC, "operator": "min_rating",
     "params": {"field": "credit_rating", "min_rating": "BBB-", "allowed_outlooks": ["Stable", "Positive"]}},
    {"id": "R2", "title": "Minimum post-issue market capitalisation", "clause": CLAUSE_TBC, "operator": "min_value",
     "params": {"metric": "market_cap_post_upper_cr", "threshold": "2000", "unit": "inr_cr"}},
    {"id": "R3", "title": "Profitability in each of the preceding three years", "clause": CLAUSE_TBC,
     "operator": "positive_for_periods", "params": {"field": "pat", "periods": 3}},
    {"id": "R4", "title": "Minimum post-issue free float", "clause": CLAUSE_TBC, "operator": "min_value",
     "params": {"metric": "free_float_post_pct", "threshold": "10", "unit": "pct"}},
    {"id": "R5", "title": "Bank holding in the issuer below limit", "clause": CLAUSE_TBC, "operator": "max_value_exclusive",
     "params": {"metric": "bank_holding_post_pct", "threshold": "1", "unit": "pct"}},
    {"id": "R6", "title": "Industry / group allotment concentration", "clause": CLAUSE_TBC, "operator": "exposure_limit",
     "params": {"category": "industry_group", "limit_cr": "50"}},
    {"id": "R7", "title": "Stop-loss from acquisition price", "clause": CLAUSE_TBC, "operator": "stop_loss",
     "params": {"pct": "5"}},
    {"id": "L1", "title": "Single issuer exposure limit", "clause": CLAUSE_TBC, "operator": "exposure_limit",
     "params": {"category": "issuer"}},
    {"id": "L2", "title": "Annual IPO investment limit", "clause": CLAUSE_TBC, "operator": "exposure_limit",
     "params": {"category": "ipo_annual"}},
    {"id": "L3", "title": "Overall capital market exposure limit", "clause": CLAUSE_TBC, "operator": "exposure_limit",
     "params": {"category": "overall_cme"}},
]

OPERATORS = {"min_rating", "min_value", "max_value_exclusive", "positive_for_periods", "exposure_limit", "stop_loss"}


class RuleError(ValueError):
    pass


def _dec(value, name: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError):
        raise RuleError(f"{name} must be a number")


def validate_rules(rules: list) -> list[dict]:
    """Strict schema check so that only supported, well-formed rules can be activated."""
    if not isinstance(rules, list) or not rules:
        raise RuleError("A policy needs at least one rule")
    seen, clean = set(), []
    for r in rules:
        if not isinstance(r, dict):
            raise RuleError("Each rule must be an object")
        rid = str(r.get("id", "")).strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", rid) or rid in seen:
            raise RuleError(f"Invalid or duplicate rule id: {rid!r}")
        seen.add(rid)
        op = r.get("operator")
        if op not in OPERATORS:
            raise RuleError(f"Rule {rid}: unsupported operator {op!r}")
        p = r.get("params") or {}
        if op == "min_rating":
            if p.get("min_rating") not in RATING_SCALE:
                raise RuleError(f"Rule {rid}: min_rating must be one of {', '.join(RATING_SCALE)}")
            if not set(p.get("allowed_outlooks") or []) <= set(OUTLOOKS):
                raise RuleError(f"Rule {rid}: allowed_outlooks must be from {', '.join(OUTLOOKS)}")
        elif op in ("min_value", "max_value_exclusive"):
            if not p.get("metric"):
                raise RuleError(f"Rule {rid}: metric is required")
            _dec(p.get("threshold"), f"Rule {rid} threshold")
        elif op == "positive_for_periods":
            if not isinstance(p.get("periods"), int) or not 1 <= p["periods"] <= 10:
                raise RuleError(f"Rule {rid}: periods must be 1-10")
        elif op == "exposure_limit":
            if p.get("category") not in EXPOSURE_CATEGORIES:
                raise RuleError(f"Rule {rid}: category must be one of {', '.join(EXPOSURE_CATEGORIES)}")
            if p.get("limit_cr") not in (None, ""):
                _dec(p["limit_cr"], f"Rule {rid} limit_cr")
        elif op == "stop_loss":
            pct = _dec(p.get("pct"), f"Rule {rid} pct")
            if not 0 < pct < 100:
                raise RuleError(f"Rule {rid}: pct must be between 0 and 100")
        clean.append({
            "id": rid, "title": str(r.get("title") or rid)[:200], "clause": str(r.get("clause") or CLAUSE_TBC)[:200],
            "page": r.get("page"), "operator": op, "params": p, "applies_to": r.get("applies_to", "all"),
            "enabled": r.get("enabled", True) is not False,
        })
    return clean


def parse_rating(text: str | None) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    t = text.replace("–", "-").replace("−", "-")
    grade = None
    for g in sorted(RATING_SCALE, key=len, reverse=True):
        if re.search(r"(?<![A-Z])" + re.escape(g) + r"(?![A-Z+\-])", t.upper()):
            grade = g
            break
    outlook = next((o for o in OUTLOOKS if o.lower() in t.lower()), None)
    return grade, outlook


@dataclass
class TestResult:
    rule_id: str
    title: str
    clause: str
    threshold: str
    actual: str
    status: str
    evidence: list[dict] = field(default_factory=list)
    message: str | None = None
    utilisation: dict | None = None


def _exposure_rows(exposures: list[CapitalExposure], category: str, name_hint: str | None) -> list[CapitalExposure]:
    rows = [e for e in exposures if e.category == category and e.is_current]
    if category in ("issuer", "industry_group"):
        hint = (name_hint or "").strip().lower()
        named = [e for e in rows if hint and e.name.strip().lower() == hint]
        return named or [e for e in rows if e.name.strip() == "*"]
    return rows


def evaluate(rules: list[dict], inputs: Inputs, metrics: list[MetricResult], exposures: list[CapitalExposure],
             issue_type: str, today: date) -> list[TestResult]:
    by_metric = {(m.key, m.period): m for m in metrics}
    by_key = {m.key: m for m in metrics if m.period == ""}
    results: list[TestResult] = []

    def metric(key: str) -> MetricResult | None:
        if key in by_key:
            return by_key[key]
        cands = [m for (k, p), m in by_metric.items() if k == key]
        return max(cands, key=lambda m: period_sort_key(m.period)) if cands else None

    for rule in rules:
        if not rule.get("enabled", True) or rule.get("applies_to", "all") not in ("all", issue_type):
            continue
        op, p = rule["operator"], rule["params"]
        r = TestResult(rule["id"], rule["title"], rule["clause"] + (f", p.{rule['page']}" if rule.get("page") else ""),
                       "", "—", "manual_review")

        if op == "min_rating":
            ref = inputs.ref(p.get("field", "credit_rating"))
            text = inputs.text(p.get("field", "credit_rating"))
            r.threshold = f"{p['min_rating']} or better, outlook {'/'.join(p.get('allowed_outlooks') or OUTLOOKS)}"
            r.evidence.append(ref.as_input() | {"value": text})
            grade, outlook = parse_rating(text)
            if text is None:
                r.message = "No credit rating found; rating must be confirmed manually"
            elif grade is None:
                r.actual, r.message = text, "Rating grade could not be read"
            else:
                r.actual = f"{grade}{'/' + outlook if outlook else ''}"
                if ref.uncertain:
                    r.message = f"Input under review: {ref.reason}"
                elif RATING_SCALE.index(grade) > RATING_SCALE.index(p["min_rating"]):
                    r.status = "fail"
                elif outlook is None:
                    r.message = "Outlook not stated"
                elif outlook == "Watch":
                    r.message = "Rating on watch: requires manual review"
                elif outlook in (p.get("allowed_outlooks") or OUTLOOKS):
                    r.status = "pass"
                else:
                    r.status = "fail"

        elif op in ("min_value", "max_value_exclusive"):
            m = metric(p["metric"])
            threshold = Decimal(str(p["threshold"]))
            unit = p.get("unit") or (m.unit if m else "")
            r.threshold = ("≥ " if op == "min_value" else "< ") + format_value(threshold, unit)
            if m is None:
                r.message = f"Metric {p['metric']} not available"
            else:
                r.evidence.append({"kind": "metric", "field": m.key, "label": m.label, "period": m.period,
                                   "value": None if m.value is None else str(m.value), "formula": m.formula})
                if m.value is None:
                    r.message = f"{m.label}: {m.message or m.status}"
                else:
                    r.actual = format_value(m.value, m.unit)
                    if m.uncertain:
                        r.message = "One or more inputs are under review"
                    else:
                        ok = m.value >= threshold if op == "min_value" else m.value < threshold
                        r.status = "pass" if ok else "fail"

        elif op == "positive_for_periods":
            n = int(p["periods"])
            key = p.get("field", "pat")
            years = [y for y in inputs.fiscal_years() if is_fiscal_year(y)][-n:]
            r.threshold = f"> 0 in each of the last {n} fiscal years"
            refs = [inputs.ref(key, y) for y in years]
            r.evidence = [x.as_input() for x in refs]
            r.actual = ", ".join(f"{x.period}: {format_value(x.value, 'inr_cr')}" for x in refs) or "—"
            if len(years) < n or any(x.value is None for x in refs):
                r.message = f"Only {sum(x.value is not None for x in refs)} of {n} fiscal years available"
            elif any(x.uncertain for x in refs):
                r.message = "One or more inputs are under review"
            else:
                r.status = "pass" if all(x.value > 0 for x in refs) else "fail"

        elif op == "exposure_limit":
            cat = p["category"]
            hint = inputs.text("industry_group") if cat == "industry_group" else inputs.text("issuer_name")
            rows = _exposure_rows(exposures, cat, hint)
            prop = by_key.get("proposed_amount_cr")
            rule_limit = Decimal(str(p["limit_cr"])) if p.get("limit_cr") not in (None, "") else None
            limit = rule_limit if rule_limit is not None else (rows[0].limit_cr if rows else None)
            utilised = sum((e.utilised_cr for e in rows), Decimal(0)) if rows else None
            r.threshold = f"Utilised + proposed ≤ {format_value(limit, 'inr_cr')}" if limit is not None else "Limit from exposure data"
            for e in rows:
                r.evidence.append({"kind": "exposure", "label": f"{EXPOSURE_CATEGORIES[cat]}: {e.name}", "value": str(e.utilised_cr),
                                   "limit": str(e.limit_cr), "as_of": e.as_of, "source": e.source})
            if prop is not None:
                r.evidence.append({"kind": "metric", "field": prop.key, "label": prop.label,
                                   "value": None if prop.value is None else str(prop.value)})
            if limit is None or utilised is None:
                r.message = ("No exposure position recorded for this " + ("group" if cat == "industry_group" else "category")
                             + (f" ({hint})" if hint and cat in ("issuer", "industry_group") else ""))
                if cat == "issuer" and limit is not None:
                    utilised = Decimal(0)
                else:
                    results.append(r)
                    continue
            if prop is None or prop.value is None:
                r.message = "Proposed application amount unavailable"
                r.utilisation = {"limit_cr": str(limit), "utilised_cr": str(utilised)}
            else:
                after = utilised + prop.value
                headroom = limit - after
                r.utilisation = {"limit_cr": str(limit), "utilised_cr": str(utilised), "proposed_cr": str(prop.value),
                                 "after_cr": str(after), "headroom_cr": str(headroom),
                                 "utilisation_pct": str(after / limit * HUNDRED) if limit else None}
                r.actual = f"{format_value(after, 'inr_cr')} after application; headroom {format_value(headroom, 'inr_cr')}"
                stale = [e for e in rows if (today - date.fromisoformat(e.as_of)).days > EXPOSURE_MAX_AGE_DAYS]
                if prop.uncertain:
                    r.message = "Proposed amount depends on inputs under review"
                elif headroom < 0:
                    r.status = "fail"
                elif stale:
                    r.status, r.message = "conditional", f"Exposure data as of {stale[0].as_of} is more than {EXPOSURE_MAX_AGE_DAYS} days old"
                else:
                    r.status = "pass"

        elif op == "stop_loss":
            pct = Decimal(str(p["pct"]))
            acq = inputs.ref("acquisition_price")
            hi = inputs.ref("price_band_high")
            r.threshold = f"Exit if price falls {pct}% below acquisition price"
            r.evidence = [acq.as_input(), hi.as_input()]
            r.status = "conditional"
            if acq.value is not None:
                trigger = acq.value * (HUNDRED - pct) / HUNDRED
                r.actual = f"Trigger {format_value(trigger, 'inr')} (acquisition {format_value(acq.value, 'inr')})"
                r.message = "Monitoring condition after allotment"
            elif hi.value is not None:
                trigger = hi.value * (HUNDRED - pct) / HUNDRED
                r.actual = f"Indicative trigger {format_value(trigger, 'inr')} at upper band"
                r.message = "Acquisition price not known before allotment; trigger to be set on the actual price"
            else:
                r.message = "Acquisition price not known before allotment"
        results.append(r)
    return results


def overall_conclusion(tests: list[TestResult] | list, policy_active: bool) -> tuple[str, str]:
    if not policy_active:
        return "blocked", "No verified, active Investment Policy: automated conclusion blocked"
    statuses = [t.status for t in tests]
    if "fail" in statuses:
        return "breach", "One or more policy checks failed"
    if "manual_review" in statuses:
        return "manual_review", "Manual review required: inputs missing or uncertain"
    if "conditional" in statuses:
        return "conditional", "Checks passed subject to stated conditions"
    return "pass", "All applicable checks passed"
