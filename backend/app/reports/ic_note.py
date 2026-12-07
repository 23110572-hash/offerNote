"""IC note content.

Each section holds three clearly labelled kinds of content:
  extracted  - facts from source documents, each with file and page
  calculated - deterministic system calculations with their formula
  narrative  - template text built only from the facts above, or AI text (OpenRouter)
               whose numbers are checked against the facts; unsupported numbers are flagged.
Recommendation fields are left for humans; the system never recommends.
"""

import json
import re
from decimal import Decimal, InvalidOperation

from app.domain import fields as fd
from app.domain.numbers import period_label
from app.llm import LlmFn
from app.reports.context import ReportContext, display_fact, display_metric, json_items, source_of

SECTION_FACTS = {
    "executive_summary": ["issuer_name", "industry", "total_issue_size", "price_band_low", "price_band_high",
                          "bid_open_date", "bid_close_date", "credit_rating"],
    "company_profile": ["issuer_name", "industry", "business_description", "promoters"],
    "issue_details": ["face_value", "price_band_low", "price_band_high", "lot_size", "total_issue_size",
                      "fresh_issue_amount", "ofs_shares", "pre_issue_shares", "post_issue_shares",
                      "promoter_holding_pre_pct", "promoter_holding_post_pct", "qib_portion_pct", "nii_portion_pct",
                      "retail_portion_pct", "bid_open_date", "bid_close_date", "anchor_bid_date", "listing_exchanges",
                      "brlms", "registrar", "market_maker", "credit_rating", "objects_of_issue"],
    "strengths": ["strengths"],
    "risks": ["key_risks"],
    "valuation": ["peer_average_pe", "industry_pe", "peers"],
    "anchor_assessment": ["anchor_price", "anchor_shares", "anchor_amount", "anchor_investor_count",
                          "subscription_qib_x", "subscription_total_x"],
    "compliance_status": ["proposed_investment", "bank_existing_shares", "industry_group"],
}
PERIODIC_FACTS = ["revenue_from_operations", "ebitda", "pat", "net_worth", "total_borrowings", "eps_diluted"]
SECTION_METRICS = {
    "executive_summary": ["market_cap_post_upper_cr", "pe_eps_x"],
    "issue_details": ["fresh_issue_shares", "dilution_pct", "market_cap_post_lower_cr", "market_cap_post_upper_cr",
                      "min_application_inr", "free_float_post_pct"],
    "valuation": ["market_cap_post_upper_cr", "pe_post_issue_x", "pe_eps_x", "pe_vs_peer_pct", "pb_post_issue_x",
                  "ev_cr", "ev_ebitda_x", "ev_sales_x"],
    "anchor_assessment": ["anchor_amount_cr", "anchor_pct_of_issue", "anchor_largest_pct", "anchor_top5_pct"],
    "compliance_status": ["proposed_shares", "proposed_amount_cr", "proposed_pct_of_issue", "bank_holding_post_pct"],
}
PERIODIC_METRICS = ["ebitda_margin_pct", "pat_margin_pct", "roe_pct", "roce_pct", "debt_to_equity_x",
                    "revenue_growth_pct", "pat_growth_pct"]
NO_AI_SECTIONS = {"compliance_status", "recommendation"}


def _fact_entry(ctx: ReportContext, key: str, period: str = "") -> dict | None:
    f = ctx.fact(key, period)
    fdef = fd.BY_KEY[key]
    if fdef.applies_to not in ("all", ctx.ws.issue_type.value):
        return None
    label = fdef.label + (f" ({period_label(period)})" if period else "")
    if f is None:
        return {"kind": "extracted", "field": key, "label": label, "period": period, "value": "Not available",
                "available": False, "source": None}
    entry = {"kind": "extracted", "field": key, "label": label, "period": period, "value": display_fact(f),
             "available": True, "source": source_of(f), "document_id": f.document_id, "page": f.page_number,
             "fact_id": f.id, "version": f.version, "status": f.status.value}
    if fdef.unit == "json":
        entry["items"] = json_items(f)
    return entry


def _metric_entry(ctx: ReportContext, key: str, period: str = "") -> dict | None:
    m = ctx.metric(key, period)
    if m is None:
        return None
    return {"kind": "calculated", "metric": key, "label": m.label + (f" ({period_label(period)})" if period and period_label(period) not in m.label else ""),
            "period": period, "value": display_metric(m), "formula": m.formula, "status": m.status, "message": m.message}


def _gather(ctx: ReportContext, key: str, years: int) -> tuple[list[dict], list[dict]]:
    facts = [e for e in (_fact_entry(ctx, k) for k in SECTION_FACTS.get(key, [])) if e]
    calcs = [e for e in (_metric_entry(ctx, k) for k in SECTION_METRICS.get(key, [])) if e]
    if key == "financial_analysis":
        fys = ctx.fiscal_years[-years:]
        for k in PERIODIC_FACTS:
            for p in fys:
                e = _fact_entry(ctx, k, p)
                if e:
                    facts.append(e)
        for k in PERIODIC_METRICS:
            for p in fys:
                e = _metric_entry(ctx, k, p)
                if e:
                    calcs.append(e)
        cagr = ctx.metric_latest("revenue_cagr_pct")
        if cagr:
            calcs.append(_metric_entry(ctx, "revenue_cagr_pct", cagr.period))
    if key == "compliance_status":
        for t in ctx.tests:
            calcs.append({"kind": "compliance", "rule_id": t.rule_id, "label": t.title, "clause": t.clause,
                          "threshold": t.threshold, "value": t.actual, "status": t.status, "message": t.message})
    return facts, calcs


def _val(entries: list[dict], key: str, field: str = "field") -> str | None:
    e = next((x for x in entries if x.get(field) == key and x.get("value") not in (None, "Not available")), None)
    return e["value"] if e else None


def template_narrative(ctx: ReportContext, key: str, facts: list[dict], calcs: list[dict]) -> str:
    issuer = _val(facts, "issuer_name") or ctx.ws.issuer_name
    parts: list[str] = []
    if key == "executive_summary":
        parts.append(f"{issuer} proposes a {'SME' if ctx.ws.issue_type.value == 'sme' else 'Mainboard'} initial public offering")
        size = _val(facts, "total_issue_size")
        lo, hi = _val(facts, "price_band_low"), _val(facts, "price_band_high")
        if size:
            parts[-1] += f" of {size}"
        if lo and hi:
            parts[-1] += f" at a price band of {lo} to {hi} per share"
        parts[-1] += "."
        mc, pe = _val(calcs, "market_cap_post_upper_cr", "metric"), _val(calcs, "pe_eps_x", "metric")
        if mc:
            parts.append(f"At the upper band the post-issue market capitalisation is {mc}" + (f" and the P/E on diluted EPS is {pe}." if pe else "."))
        parts.append(f"Investment Policy status: {ctx.conclusion_text}.")
        open_crit = sum(1 for e in ctx.exceptions if e.status == "open" and e.severity == "critical")
        open_all = sum(1 for e in ctx.exceptions if e.status == "open")
        parts.append(f"{open_all} exception(s) are open, of which {open_crit} critical." if open_all else "No open exceptions.")
    elif key == "company_profile":
        ind = _val(facts, "industry")
        parts.append(f"{issuer}" + (f" operates in {ind}." if ind else "; industry not yet captured."))
        desc = _val(facts, "business_description")
        if desc:
            parts.append(desc)
        prom = _val(facts, "promoters")
        if prom:
            parts.append(f"Promoters: {prom}.")
    elif key == "issue_details":
        fresh, ofs = _val(facts, "fresh_issue_amount"), _val(facts, "ofs_shares")
        if fresh or ofs:
            parts.append("The offer comprises " + " and ".join(
                x for x in ((f"a fresh issue of {fresh}" if fresh else None), (f"an offer for sale of {ofs} shares" if ofs else None)) if x) + ".")
        dil, ff = _val(calcs, "dilution_pct", "metric"), _val(calcs, "free_float_post_pct", "metric")
        if dil:
            parts.append(f"Dilution from the fresh issue is {dil}.")
        if ff:
            parts.append(f"Post-issue free float is {ff}.")
        lot, minapp = _val(facts, "lot_size"), _val(calcs, "min_application_inr", "metric")
        if lot and minapp:
            parts.append(f"The bid lot is {lot} shares (minimum application {minapp} at the upper band).")
    elif key == "financial_analysis":
        fys = ctx.fiscal_years[-3:]
        for p in fys[-2:]:
            rev = _val([f for f in facts if f["period"] == p], "revenue_from_operations")
            pat = _val([f for f in facts if f["period"] == p], "pat")
            if rev or pat:
                parts.append(f"In {period_label(p)}, revenue from operations was {rev or 'not available'} and profit after tax was {pat or 'not available'}.")
        for mk, label in (("revenue_growth_pct", "Revenue growth"), ("ebitda_margin_pct", "EBITDA margin"),
                          ("pat_margin_pct", "PAT margin"), ("roe_pct", "ROE"), ("debt_to_equity_x", "Debt to equity")):
            e = next((c for c in calcs if c.get("metric") == mk and c["period"] == (fys[-1] if fys else "") and c["status"] == "ok"), None)
            if e:
                parts.append(f"{label} for {period_label(e['period'])}: {e['value']}.")
        if not parts:
            parts.append("Restated financial information has not been extracted yet.")
    elif key in ("strengths", "risks"):
        f = facts[0] if facts else None
        if f and f.get("items"):
            parts.append(f"{len(f['items'])} {'strengths' if key == 'strengths' else 'risk factors'} are summarised below from {f['source']}.")
        else:
            parts.append("Not yet captured from the offer document; to be completed by the analyst.")
    elif key == "valuation":
        pe, prem = _val(calcs, "pe_eps_x", "metric"), _val(calcs, "pe_vs_peer_pct", "metric")
        peer = _val(facts, "peer_average_pe")
        if pe:
            parts.append(f"At the upper band the issue is priced at {pe} diluted EPS.")
        if peer and prem:
            parts.append(f"The listed peer average P/E is {peer}, a premium/(discount) of {prem}.")
        ev = _val(calcs, "ev_ebitda_x", "metric")
        if ev:
            parts.append(f"EV/EBITDA is {ev}.")
        if not parts:
            parts.append("Valuation inputs are incomplete; see the calculation table.")
    elif key == "anchor_assessment":
        amt, pct, top = (_val(calcs, k, "metric") for k in ("anchor_amount_cr", "anchor_pct_of_issue", "anchor_largest_pct"))
        cnt = _val(facts, "anchor_investor_count")
        if amt:
            parts.append(f"Anchor investors were allotted {amt}" + (f" ({pct} of the issue)" if pct else "") + (f" across {cnt} investors." if cnt else "."))
            if top:
                parts.append(f"The largest single anchor allocation is {top} of the anchor book.")
        else:
            parts.append("Anchor allocation data is not yet available.")
    elif key == "compliance_status":
        parts.append(f"{ctx.conclusion_text}.")
        if ctx.policy:
            parts.append(f"Policy version: {ctx.policy.name} ({ctx.policy.version_label}).")
        counts = {}
        for t in ctx.tests:
            counts[t.status] = counts.get(t.status, 0) + 1
        if counts:
            parts.append(", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(counts.items())) + ".")
    elif key == "recommendation":
        parts.append("To be completed by the reviewer. The system does not make or execute investment decisions.")
    return " ".join(parts)


_NUM_IN_TEXT = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[Decimal]:
    out = []
    for m in _NUM_IN_TEXT.findall(text or ""):
        try:
            out.append(Decimal(m.replace(",", "")))
        except InvalidOperation:
            pass
    return out


def unsupported_numbers(narrative: str, facts: list[dict], calcs: list[dict]) -> list[str]:
    allowed = set()
    for e in facts + calcs:
        for k in ("value", "label", "period", "formula", "threshold"):
            allowed.update(_numbers(str(e.get(k) or "")))
        for it in e.get("items") or []:
            allowed.update(_numbers(it))
    bad = []
    for raw in _NUM_IN_TEXT.findall(narrative or ""):
        try:
            n = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        if abs(n) < 10 and n == n.to_integral_value():
            continue  # small counts such as "three years" written as digits
        places = -n.as_tuple().exponent if n.as_tuple().exponent < 0 else 0
        q = Decimal(1).scaleb(-places)
        if not any(a == n or a.quantize(q) == n for a in allowed if a.is_finite()):
            bad.append(raw)
    return bad


def ai_narrative(llm: LlmFn, ctx: ReportContext, title: str, facts: list[dict], calcs: list[dict]) -> str:
    payload = {
        "issuer": ctx.ws.issuer_name, "section": title,
        "extracted_facts": [{k: e.get(k) for k in ("label", "value", "items", "source")} for e in facts if e.get("available", True)],
        "calculations": [{k: e.get(k) for k in ("label", "value", "formula", "status")} for e in calcs],
    }
    system = ("Write one or two concise paragraphs for this section of a bank's Investment Committee note. Use ONLY the "
              "facts and calculations provided; copy numbers exactly as given; do not add numbers, opinions on whether "
              "to invest, or recommendations. Mention when an item is unavailable. Return {\"narrative\": str}.")
    resp = llm(system, json.dumps(payload, ensure_ascii=False, default=str))
    return str(resp.get("narrative") or "").strip()[:4000]


def build_sections(ctx: ReportContext, config: dict, llm: LlmFn | None) -> tuple[list[dict], str]:
    years = int(config.get("financial_years", 3))
    sections, used_ai, used_template = [], False, False
    for s in config["sections"]:
        if not s.get("enabled", True):
            continue
        key, title = s["key"], s["title"]
        facts, calcs = _gather(ctx, key, years)
        narrative, source, flags = template_narrative(ctx, key, facts, calcs), "template", []
        if llm is not None and key not in NO_AI_SECTIONS:
            try:
                text = ai_narrative(llm, ctx, title, facts, calcs)
                if text:
                    narrative, source = text, "ai"
                    flags = unsupported_numbers(text, facts, calcs)
            except Exception as exc:  # AI failure falls back to template text, recorded on the section
                flags = [f"AI narrative unavailable: {type(exc).__name__}"]
        used_ai |= source == "ai"
        used_template |= source == "template"
        sections.append({"key": key, "title": title, "facts": facts, "calculations": calcs, "narrative": narrative,
                         "narrative_source": source, "unsupported_numbers": flags, "reviewer_status": "pending"})
    return sections, "mixed" if used_ai and used_template else ("ai" if used_ai else "template")
