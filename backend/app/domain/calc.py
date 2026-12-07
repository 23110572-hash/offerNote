"""Deterministic financial calculation engine.

- Python Decimal arithmetic on unrounded inputs; rounding happens only for display.
- Every result records its formula, inputs (with fact id and source page), period and unit.
- Distinct outcomes: ok | not_meaningful | unavailable | not_applicable | error.
- Guards: missing inputs, division by zero, negative denominators, non-comparable
  periods, loss-making issuers (no P/E), sector applicability (banks/NBFCs: no EV/EBITDA).
No language model is involved in any calculation.
"""

from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal, getcontext

from app.domain.fields import BY_KEY
from app.domain.numbers import is_fiscal_year, period_label, period_sort_key
from app.domain.reconcile import Group
from database.models import ExtractedFact, FactStatus

getcontext().prec = 34
D = Decimal
HUNDRED, CRORE, ZERO = D(100), D(10_000_000), D(0)
REVIEW_THRESHOLD = 0.8
FINANCIAL_SECTOR_WORDS = ("bank", "nbfc", "non-banking", "financial services", "lending", "housing finance", "microfinance")


@dataclass
class Ref:
    field: str
    period: str
    value: Decimal | None
    fact: ExtractedFact | None
    uncertain: bool = False
    reason: str | None = None

    def as_input(self) -> dict:
        f = self.fact
        src = None
        if f is not None:
            src = f"{f.document.file_name} p.{f.page_number}" if f.document else "Analyst input"
        return {
            "kind": "fact", "field": self.field, "label": BY_KEY[self.field].label if self.field in BY_KEY else self.field,
            "period": self.period, "value": None if self.value is None else str(self.value),
            "fact_id": f.id if f else None, "version": f.version if f else None, "source": src,
            "uncertain": self.uncertain, "reason": self.reason,
        }


@dataclass
class MetricResult:
    key: str
    label: str
    category: str
    period: str
    unit: str
    formula: str
    value: Decimal | None = None
    status: str = "ok"
    message: str | None = None
    inputs: list[dict] = field(default_factory=list)

    @property
    def uncertain(self) -> bool:
        return any(i.get("uncertain") for i in self.inputs)


class Inputs:
    def __init__(self, groups: dict[tuple[str, str], Group]):
        self.groups = groups

    def ref(self, key: str, period: str = "") -> Ref:
        g = self.groups.get((key, period))
        if g is None:
            return Ref(key, period, None, None, reason="not found")
        if g.conflict:
            return Ref(key, period, None, None, True, "conflicting sources, not resolved")
        f = g.selected
        if f is None:
            return Ref(key, period, None, None, bool(g.unusable), "value could not be normalised" if g.unusable else "not found")
        uncertain = f.status != FactStatus.validated and (f.confidence < REVIEW_THRESHOLD or f.status == FactStatus.needs_review)
        return Ref(key, period, f.value_num, f, uncertain, "low confidence / needs review" if uncertain else None)

    def text(self, key: str) -> str | None:
        g = self.groups.get((key, ""))
        return g.selected.value_text if g and g.selected else None

    def json(self, key: str) -> Ref:
        g = self.groups.get((key, ""))
        f = g.selected if g else None
        r = Ref(key, "", None, f, reason=None if f else "not found")
        r.json = f.value_json if f else None  # type: ignore[attr-defined]
        return r

    def fiscal_years(self) -> list[str]:
        periods = {p for (k, p), g in self.groups.items()
                   if k in ("revenue_from_operations", "pat") and is_fiscal_year(p) and (g.selected or g.conflict)}
        return sorted(periods, key=period_sort_key)


def _m(key, label, category, period, unit, formula) -> MetricResult:
    return MetricResult(key, label, category, period, unit, formula)


def _need(m: MetricResult, *refs: Ref) -> bool:
    """Attach inputs; mark unavailable if any is missing. Returns True when all present."""
    for r in refs:
        m.inputs.append(r.as_input())
    missing = [r for r in refs if r.value is None]
    if missing:
        m.status = "unavailable"
        m.message = "Missing input: " + "; ".join(
            f"{BY_KEY[r.field].label if r.field in BY_KEY else r.field}"
            f"{' (' + period_label(r.period) + ')' if r.period else ''} - {r.reason}" for r in missing)
        return False
    return True


def _metric_ref(m: MetricResult, other: MetricResult) -> None:
    m.inputs.append({"kind": "metric", "field": other.key, "label": other.label, "period": other.period,
                     "value": None if other.value is None else str(other.value), "uncertain": other.uncertain})


def _divide(m: MetricResult, num: Decimal, den: Decimal, scale: Decimal = D(1), den_label: str = "denominator",
            negative_den: str = "error") -> None:
    if den == 0:
        m.status, m.message = "error", f"Division by zero ({den_label} is zero)"
        return
    if den < 0:
        m.status = negative_den
        m.message = f"Negative {den_label}; ratio is not meaningful"
        return
    m.value = num / den * scale


def compute(inputs: Inputs) -> list[MetricResult]:
    out: list[MetricResult] = []
    fys = inputs.fiscal_years()
    latest = fys[-1] if fys else None
    industry = (inputs.text("industry") or "").lower()
    financial_sector = any(w in industry for w in FINANCIAL_SECTOR_WORDS)
    ebitda_by_period: dict[str, MetricResult] = {}

    # ---------------------------------------------------------------- per fiscal year
    for p in fys:
        rev = inputs.ref("revenue_from_operations", p)
        pat = inputs.ref("pat", p)

        e = _m("ebitda", "EBITDA", "profitability", p, "inr_cr", "Reported EBITDA")
        rep = inputs.ref("ebitda", p)
        if rep.value is not None:
            _need(e, rep)
            e.value = rep.value
        else:
            e.formula = "Profit before tax + Finance costs + Depreciation & amortisation - Other income"
            pbt, fin, dep, oth = (inputs.ref(k, p) for k in ("profit_before_tax", "finance_costs", "depreciation", "other_income"))
            if _need(e, pbt, fin, dep, oth):
                e.value = pbt.value + fin.value + dep.value - oth.value
        ebitda_by_period[p] = e
        out.append(e)

        m = _m("ebitda_margin_pct", "EBITDA margin", "profitability", p, "pct", "EBITDA / Revenue from operations x 100")
        _metric_ref(m, e)
        if e.value is None:
            m.status, m.message = "unavailable", "EBITDA unavailable"
            m.inputs.append(rev.as_input())
        elif _need(m, rev):
            _divide(m, e.value, rev.value, HUNDRED, "revenue")
        out.append(m)

        m = _m("pat_margin_pct", "PAT margin", "profitability", p, "pct", "Profit after tax / Revenue from operations x 100")
        if _need(m, pat, rev):
            _divide(m, pat.value, rev.value, HUNDRED, "revenue")
        out.append(m)

        nw = inputs.ref("net_worth", p)
        m = _m("roe_pct", "Return on equity (closing)", "returns", p, "pct", "Profit after tax / Closing net worth x 100")
        if _need(m, pat, nw):
            _divide(m, pat.value, nw.value, HUNDRED, "net worth", negative_den="not_meaningful")
        out.append(m)

        pbt, fin, debt = inputs.ref("profit_before_tax", p), inputs.ref("finance_costs", p), inputs.ref("total_borrowings", p)
        m = _m("roce_pct", "Return on capital employed", "returns", p, "pct",
               "(Profit before tax + Finance costs) / (Net worth + Total borrowings) x 100")
        if _need(m, pbt, fin, nw, debt):
            _divide(m, pbt.value + fin.value, nw.value + debt.value, HUNDRED, "capital employed", negative_den="not_meaningful")
        out.append(m)

        ta = inputs.ref("total_assets", p)
        m = _m("roa_pct", "Return on assets", "returns", p, "pct", "Profit after tax / Total assets x 100")
        if _need(m, pat, ta):
            _divide(m, pat.value, ta.value, HUNDRED, "total assets")
        out.append(m)

        m = _m("debt_to_equity_x", "Debt to equity", "leverage", p, "x", "Total borrowings / Net worth")
        if _need(m, debt, nw):
            _divide(m, debt.value, nw.value, D(1), "net worth", negative_den="not_meaningful")
        out.append(m)

    # ---------------------------------------------------------------- growth (consecutive fiscal years only)
    def fy_year(p: str) -> int:
        return int(p[2:])

    for prev, cur in zip(fys, fys[1:]):
        for key, label, field_key in (("revenue_growth_pct", "Revenue growth", "revenue_from_operations"),
                                      ("pat_growth_pct", "PAT growth", "pat")):
            m = _m(key, label, "growth", cur, "pct", f"({label.split()[0]} {cur} / {label.split()[0]} {prev} - 1) x 100")
            a, b = inputs.ref(field_key, cur), inputs.ref(field_key, prev)
            if fy_year(cur) - fy_year(prev) != 1:
                _need(m, a, b)
                m.status, m.message, m.value = "error", f"Non-comparable periods: {prev} and {cur} are not consecutive", None
            elif _need(m, a, b):
                if b.value <= 0:
                    m.status, m.message = "not_meaningful", f"Base period value is zero or negative ({prev})"
                else:
                    m.value = (a.value / b.value - 1) * HUNDRED
            out.append(m)

    if len(fys) >= 3:
        first, n = fys[0], fy_year(fys[-1]) - fy_year(fys[0])
        m = _m("revenue_cagr_pct", f"Revenue CAGR ({first}-{latest})", "growth", latest, "pct",
               f"((Revenue {latest} / Revenue {first}) ^ (1/{n}) - 1) x 100")
        a, b = inputs.ref("revenue_from_operations", latest), inputs.ref("revenue_from_operations", first)
        if _need(m, a, b):
            if b.value <= 0 or a.value <= 0:
                m.status, m.message = "not_meaningful", "CAGR needs positive start and end values"
            else:
                m.value = ((a.value / b.value) ** (D(1) / D(n)) - 1) * HUNDRED
        out.append(m)

    # ---------------------------------------------------------------- issue structure
    pre, post = inputs.ref("pre_issue_shares"), inputs.ref("post_issue_shares")
    hi, lo, lot = inputs.ref("price_band_high"), inputs.ref("price_band_low"), inputs.ref("lot_size")
    fresh_amt = inputs.ref("fresh_issue_amount")

    m = _m("fresh_issue_shares", "New shares issued (fresh issue)", "issue", "", "shares", "Post-issue shares - Pre-issue shares")
    if _need(m, post, pre):
        if post.value < pre.value:
            m.status, m.message = "error", "Post-issue shares are fewer than pre-issue shares"
        else:
            m.value = post.value - pre.value
            if m.value == 0:
                m.message = "Pure offer for sale: no fresh share capital"
    fresh_shares = m
    out.append(m)

    m = _m("dilution_pct", "Dilution from fresh issue", "issue", "", "pct", "New shares / Post-issue shares x 100")
    _metric_ref(m, fresh_shares)
    if fresh_shares.value is None:
        m.status, m.message = "unavailable", "New share count unavailable"
    else:
        _divide(m, fresh_shares.value, post.value, HUNDRED, "post-issue shares")
    out.append(m)

    mcap = {}
    for key, ref, label in (("market_cap_post_upper_cr", hi, "upper"), ("market_cap_post_lower_cr", lo, "lower")):
        m = _m(key, f"Post-issue market capitalisation ({label} band)", "issue", "", "inr_cr",
               f"Post-issue shares x Price band {label} / 1,00,00,000")
        if _need(m, post, ref):
            m.value = post.value * ref.value / CRORE
            if label == "lower" and fresh_shares.value:
                m.message = "Uses the post-issue share count as disclosed (at the upper band)"
        mcap[label] = m
        out.append(m)

    m = _m("min_application_inr", "Minimum application amount (upper band)", "issue", "", "inr", "Bid lot x Price band upper")
    if _need(m, lot, hi):
        m.value = lot.value * hi.value
    out.append(m)

    ph = inputs.ref("promoter_holding_post_pct")
    m = _m("free_float_post_pct", "Post-issue free float", "issue", "", "pct", "100 - Promoter & group holding post-issue (%)")
    if _need(m, ph):
        if not 0 <= ph.value <= 100:
            m.status, m.message = "error", "Promoter holding outside 0-100%"
        else:
            m.value = HUNDRED - ph.value
    out.append(m)

    # ---------------------------------------------------------------- valuation (latest fiscal year, upper band)
    mc = mcap["upper"]
    if latest:
        pat = inputs.ref("pat", latest)
        m = _m("pe_post_issue_x", f"P/E on post-issue market cap ({latest})", "valuation", latest, "x",
               f"Post-issue market cap (upper band) / PAT {latest}")
        _metric_ref(m, mc)
        if mc.value is None:
            m.status, m.message = "unavailable", "Market capitalisation unavailable"
            m.inputs.append(pat.as_input())
        elif _need(m, pat):
            if pat.value <= 0:
                m.status, m.message = "not_meaningful", "Loss-making issuer: P/E is not meaningful"
            else:
                m.value = mc.value / pat.value
        out.append(m)

        eps = inputs.ref("eps_diluted", latest)
        m = _m("pe_eps_x", f"P/E on diluted EPS ({latest})", "valuation", latest, "x", f"Price band upper / Diluted EPS {latest}")
        if _need(m, hi, eps):
            if eps.value <= 0:
                m.status, m.message = "not_meaningful", "Negative or zero EPS: P/E is not meaningful"
            else:
                m.value = hi.value / eps.value
        pe_eps = m
        out.append(m)

        peer = inputs.ref("peer_average_pe")
        m = _m("pe_vs_peer_pct", "Premium / (discount) to peer average P/E", "valuation", latest, "pct",
               "(P/E on diluted EPS / Peer average P/E - 1) x 100")
        _metric_ref(m, pe_eps)
        if pe_eps.value is None:
            m.status, m.message = pe_eps.status if pe_eps.status != "ok" else "unavailable", "Issuer P/E unavailable or not meaningful"
            m.inputs.append(peer.as_input())
        elif _need(m, peer):
            _divide(m, pe_eps.value, peer.value, D(1), "peer P/E")
            if m.value is not None:
                m.value = (m.value - 1) * HUNDRED
        out.append(m)

        nw = inputs.ref("net_worth", latest)
        m = _m("pb_post_issue_x", "P/B on post-issue net worth", "valuation", latest, "x",
               f"Post-issue market cap / (Net worth {latest} + Fresh issue amount)")
        _metric_ref(m, mc)
        if mc.value is None:
            m.status, m.message = "unavailable", "Market capitalisation unavailable"
        elif _need(m, nw, fresh_amt):
            _divide(m, mc.value, nw.value + fresh_amt.value, D(1), "post-issue net worth", negative_den="not_meaningful")
        out.append(m)

        debt, cash = inputs.ref("total_borrowings", latest), inputs.ref("cash_and_equivalents", latest)
        ev = _m("ev_cr", "Enterprise value (upper band)", "valuation", latest, "inr_cr",
                f"Post-issue market cap + Total borrowings {latest} - Cash & equivalents {latest}")
        _metric_ref(ev, mc)
        if mc.value is None:
            ev.status, ev.message = "unavailable", "Market capitalisation unavailable"
        elif _need(ev, debt, cash):
            ev.value = mc.value + debt.value - cash.value
        out.append(ev)

        e = ebitda_by_period.get(latest)
        rev = inputs.ref("revenue_from_operations", latest)
        for key, label, den_metric, den_ref in (("ev_ebitda_x", "EV / EBITDA", e, None), ("ev_sales_x", "EV / Sales", None, rev)):
            m = _m(key, f"{label} ({latest})", "valuation", latest, "x",
                   f"Enterprise value / {'EBITDA' if den_metric else 'Revenue from operations'} {latest}")
            _metric_ref(m, ev)
            if financial_sector:
                m.status, m.message = "not_applicable", "Not used for banks / NBFCs; use P/B and ROE"
            elif ev.value is None:
                m.status, m.message = "unavailable", "Enterprise value unavailable"
            elif den_metric is not None:
                _metric_ref(m, den_metric)
                if den_metric.value is None:
                    m.status, m.message = "unavailable", "EBITDA unavailable"
                else:
                    _divide(m, ev.value, den_metric.value, D(1), "EBITDA", negative_den="not_meaningful")
            elif _need(m, den_ref):
                _divide(m, ev.value, den_ref.value, D(1), "revenue")
            out.append(m)

    # ---------------------------------------------------------------- anchor
    a_shares, a_price, a_amt = inputs.ref("anchor_shares"), inputs.ref("anchor_price"), inputs.ref("anchor_amount")
    size = inputs.ref("total_issue_size")
    m = _m("anchor_amount_cr", "Anchor amount", "anchor", "", "inr_cr", "Reported anchor amount")
    if a_amt.value is not None:
        _need(m, a_amt)
        m.value = a_amt.value
    else:
        m.formula = "Anchor shares x Anchor price / 1,00,00,000"
        if _need(m, a_shares, a_price):
            m.value = a_shares.value * a_price.value / CRORE
    anchor_amt = m
    out.append(m)

    m = _m("anchor_pct_of_issue", "Anchor portion of total issue", "anchor", "", "pct", "Anchor amount / Total issue size x 100")
    _metric_ref(m, anchor_amt)
    if anchor_amt.value is None:
        m.status, m.message = "unavailable", "Anchor amount unavailable"
        m.inputs.append(size.as_input())
    elif _need(m, size):
        _divide(m, anchor_amt.value, size.value, HUNDRED, "issue size")
    out.append(m)

    alloc = inputs.json("anchor_allocations")
    rows = getattr(alloc, "json", None) or []
    shares = []
    for row in rows if isinstance(rows, list) else []:
        try:
            shares.append(D(str(row.get("shares"))))
        except Exception:  # noqa: BLE001 - malformed row is reported, not guessed
            shares = []
            break
    for key, label, top in (("anchor_largest_pct", "Largest single anchor allocation", 1),
                            ("anchor_top5_pct", "Top-5 anchor allocations", 5)):
        m = _m(key, label, "anchor", "", "pct", f"Sum of top {top} allocation(s) / Total anchor shares x 100")
        m.inputs.append(alloc.as_input() | {"value": f"{len(shares)} allocations"})
        if not shares:
            m.status, m.message = "unavailable", "Anchor allocation list unavailable"
        else:
            _divide(m, sum(sorted(shares, reverse=True)[:top]), sum(shares), HUNDRED, "total anchor shares")
        out.append(m)

    # ---------------------------------------------------------------- proposed bank investment
    prop, existing = inputs.ref("proposed_investment"), inputs.ref("bank_existing_shares")
    m = _m("proposed_shares", "Shares applied for (upper band, whole lots)", "exposure", "", "shares",
           "floor(Proposed investment x 1,00,00,000 / Price band upper / Bid lot) x Bid lot")
    if _need(m, prop, hi, lot):
        if hi.value <= 0 or lot.value <= 0:
            m.status, m.message = "error", "Price and lot size must be positive"
        else:
            lots = (prop.value * CRORE / hi.value / lot.value).to_integral_value(rounding=ROUND_FLOOR)
            m.value = lots * lot.value
    prop_shares = m
    out.append(m)

    m = _m("proposed_amount_cr", "Application amount (upper band)", "exposure", "", "inr_cr",
           "Shares applied for x Price band upper / 1,00,00,000")
    _metric_ref(m, prop_shares)
    if prop_shares.value is None:
        m.status, m.message = "unavailable", "Share count unavailable"
    else:
        m.value = prop_shares.value * hi.value / CRORE
    prop_amt = m
    out.append(m)

    m = _m("proposed_pct_of_issue", "Application as % of issue", "exposure", "", "pct", "Application amount / Total issue size x 100")
    _metric_ref(m, prop_amt)
    if prop_amt.value is None:
        m.status, m.message = "unavailable", "Application amount unavailable"
    elif _need(m, size):
        _divide(m, prop_amt.value, size.value, HUNDRED, "issue size")
    out.append(m)

    m = _m("bank_holding_post_pct", "Bank holding post-issue (if fully allotted)", "exposure", "", "pct",
           "(Shares applied for + Existing shares) / Post-issue shares x 100")
    _metric_ref(m, prop_shares)
    if prop_shares.value is None:
        m.status, m.message = "unavailable", "Share count unavailable"
        m.inputs.extend([existing.as_input(), post.as_input()])
    elif _need(m, existing, post):
        _divide(m, prop_shares.value + existing.value, post.value, HUNDRED, "post-issue shares")
    out.append(m)

    return out
