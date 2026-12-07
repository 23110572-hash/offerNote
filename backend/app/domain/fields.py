"""Financial field dictionary (versioned in code).

Each field defines its normalised unit, whether it is period-based, whether it is
mandatory (critical / non-critical), and the table-row label patterns used to find it.

Normalised units:
  inr_cr  rupees crore            inr     rupees (per share / per application)
  shares  number of equity shares pct     percent (0-100)
  x       times / ratio           count   plain count
  text    free text               date    ISO date (YYYY-MM-DD)
  json    structured list (anchor allocations, risks, objects of the issue)
"""

import re
from dataclasses import dataclass

DICTIONARY_VERSION = "2026.12-v1"

CATEGORIES = {
    "issuer": "Issuer",
    "issue": "Issue details",
    "financials": "Restated financials",
    "valuation": "Valuation & peers",
    "market": "Market data",
    "anchor": "Anchor allocation",
    "risk": "Risks, strengths & objects",
    "internal": "Bank inputs",
}


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    category: str
    unit: str
    periodic: bool = False
    mandatory: str = "optional"  # critical | non_critical | optional
    patterns: tuple[str, ...] = ()  # regexes matched against normalised table-row labels
    exclude: tuple[str, ...] = ()
    applies_to: str = "all"  # all | mainboard | sme
    market_data: bool = False  # changeable market information: needs a retrieval timestamp
    help: str = ""

    def matches(self, label: str) -> bool:
        if any(re.search(x, label) for x in self.exclude):
            return False
        return any(re.search(p, label) for p in self.patterns)


F = FieldDef
FIELDS: list[FieldDef] = [
    # ---------------------------------------------------------------- issuer
    F("issuer_name", "Issuer name", "issuer", "text", mandatory="critical"),
    F("industry", "Industry / sector", "issuer", "text", mandatory="critical"),
    F("business_description", "Business description", "issuer", "text", mandatory="non_critical"),
    F("promoters", "Promoters", "issuer", "text", mandatory="non_critical"),
    F("industry_group", "Industry / group classification (for concentration limit)", "internal", "text",
      mandatory="critical", help="As classified by the bank for the industry/group allotment limit"),
    # ---------------------------------------------------------------- issue
    F("face_value", "Face value per share", "issue", "inr", mandatory="critical"),
    F("price_band_low", "Price band - lower", "issue", "inr", mandatory="critical"),
    F("price_band_high", "Price band - upper", "issue", "inr", mandatory="critical"),
    F("lot_size", "Bid lot (minimum bid)", "issue", "shares", mandatory="critical"),
    F("total_issue_size", "Total issue size", "issue", "inr_cr", mandatory="critical"),
    F("fresh_issue_amount", "Fresh issue amount", "issue", "inr_cr", mandatory="non_critical",
      help="Zero for a pure offer for sale"),
    F("ofs_shares", "Offer for sale - shares", "issue", "shares", mandatory="non_critical"),
    F("pre_issue_shares", "Pre-issue equity shares", "issue", "shares", mandatory="critical"),
    F("post_issue_shares", "Post-issue equity shares (at upper band)", "issue", "shares", mandatory="critical"),
    F("promoter_holding_pre_pct", "Promoter & group holding - pre-issue", "issue", "pct", mandatory="non_critical"),
    F("promoter_holding_post_pct", "Promoter & group holding - post-issue", "issue", "pct", mandatory="critical"),
    F("qib_portion_pct", "QIB portion", "issue", "pct", mandatory="non_critical"),
    F("nii_portion_pct", "Non-institutional portion", "issue", "pct", mandatory="non_critical"),
    F("retail_portion_pct", "Retail portion", "issue", "pct", mandatory="non_critical"),
    F("bid_open_date", "Bid/offer opening date", "issue", "date", mandatory="critical"),
    F("bid_close_date", "Bid/offer closing date", "issue", "date", mandatory="critical"),
    F("anchor_bid_date", "Anchor investor bidding date", "issue", "date", mandatory="non_critical"),
    F("listing_exchanges", "Proposed listing", "issue", "text", mandatory="non_critical"),
    F("brlms", "Book running lead managers", "issue", "text", mandatory="non_critical"),
    F("registrar", "Registrar to the offer", "issue", "text", mandatory="optional"),
    F("market_maker", "Market maker", "issue", "text", mandatory="critical", applies_to="sme"),
    F("credit_rating", "Credit rating & outlook", "issue", "text", mandatory="critical",
      help="e.g. CRISIL A+/Stable"),
    # ---------------------------------------------------------------- restated financials
    F("revenue_from_operations", "Revenue from operations", "financials", "inr_cr", True, "critical",
      (r"^revenue from operations?\b", r"^income from operations\b", r"^total revenue from operations\b")),
    F("other_income", "Other income", "financials", "inr_cr", True, "non_critical", (r"^other income\b",)),
    F("total_income", "Total income", "financials", "inr_cr", True, "non_critical", (r"^total income\b",)),
    F("ebitda", "EBITDA", "financials", "inr_cr", True, "non_critical",
      (r"^ebitda\b", r"^earnings before interest,? tax(es)?,? depreciation", r"^operating ebitda\b"),
      (r"margin", r"%")),
    F("depreciation", "Depreciation & amortisation", "financials", "inr_cr", True, "non_critical",
      (r"^depreciation and amorti[sz]ation", r"^depreciation\b")),
    F("finance_costs", "Finance costs", "financials", "inr_cr", True, "non_critical",
      (r"^finance costs?\b", r"^interest expenses?\b")),
    F("profit_before_tax", "Profit before tax", "financials", "inr_cr", True, "critical",
      (r"^(restated )?profit\s*/?\s*(\(loss\)\s*)?before (exceptional items and )?tax",)),
    F("pat", "Profit after tax", "financials", "inr_cr", True, "critical",
      (r"^profit\s*/?\s*(\(loss\)\s*)?for the (year|period)\b", r"^profit after tax\b", r"^net profit\b",
       r"^restated profit\s*/?\s*(\(loss\)\s*)?for the (year|period)"),
      (r"attributable to non", r"other comprehensive", r"margin", r"%", r"before (exceptional items and )?tax", r"ratio",
       r"as per audited")),
    F("total_assets", "Total assets", "financials", "inr_cr", True, "non_critical", (r"^total assets\b",)),
    F("total_liabilities", "Total liabilities", "financials", "inr_cr", True, "optional", (r"^total liabilities\b",),
      (r"equity and",)),
    F("net_worth", "Net worth (total equity)", "financials", "inr_cr", True, "critical",
      (r"^net worth\b", r"^total equity\b", r"^equity attributable to (the )?(equity )?(share)?holders of"),
      (r"and liabilities", r"return on", r"%")),
    F("total_borrowings", "Total borrowings", "financials", "inr_cr", True, "critical",
      (r"^total borrowings\b", r"^borrowings$", r"^total debt\b"), (r"to equity", r"ratio")),
    F("cash_and_equivalents", "Cash & cash equivalents", "financials", "inr_cr", True, "non_critical",
      (r"^cash and cash equivalents\b", r"^cash and bank balances\b"), (r"net (increase|decrease)", r"beginning", r"end of", r"other bank")),
    F("current_assets", "Total current assets", "financials", "inr_cr", True, "optional", (r"^total current assets\b",)),
    F("current_liabilities", "Total current liabilities", "financials", "inr_cr", True, "optional",
      (r"^total current liabilities\b",)),
    F("cash_flow_operations", "Net cash from operating activities", "financials", "inr_cr", True, "non_critical",
      (r"^net cash (flows? )?(generated from|from|used in|generated from / \(used in\)|\(used in\) ?/ ?generated from) operating",)),
    F("eps_basic", "EPS - basic", "financials", "inr", True, "non_critical",
      (r"^basic eps\b", r"^(restated )?earnings per (equity )?share.*basic", r"^basic( earnings per share)?\b"),
      (r"diluted",)),
    F("eps_diluted", "EPS - diluted", "financials", "inr", True, "critical",
      (r"^diluted eps\b", r"^(restated )?earnings per (equity )?share.*diluted", r"^diluted( earnings per share)?\b"),
      (r"^basic and diluted",)),
    F("nav_per_share", "Net asset value per share", "financials", "inr", True, "non_critical",
      (r"^net asset value per (equity )?share\b", r"^nav per (equity )?share\b")),
    # ---------------------------------------------------------------- valuation & peers
    F("peer_average_pe", "Peer average P/E", "valuation", "x", mandatory="non_critical"),
    F("industry_pe", "Industry P/E (as disclosed)", "valuation", "x", mandatory="optional"),
    F("peers", "Listed peers (basis for offer price)", "valuation", "json", mandatory="non_critical",
      help='[{"name":..,"pe":..,"ronw_pct":..}]'),
    # ---------------------------------------------------------------- market data (time-stamped snapshots)
    F("subscription_total_x", "Subscription - total (times)", "market", "x", mandatory="optional", market_data=True),
    F("subscription_qib_x", "Subscription - QIB (times)", "market", "x", mandatory="optional", market_data=True),
    F("subscription_nii_x", "Subscription - NII (times)", "market", "x", mandatory="optional", market_data=True),
    F("subscription_retail_x", "Subscription - retail (times)", "market", "x", mandatory="optional", market_data=True),
    # ---------------------------------------------------------------- anchor
    F("anchor_price", "Anchor allocation price", "anchor", "inr", mandatory="non_critical"),
    F("anchor_shares", "Shares allocated to anchors", "anchor", "shares", mandatory="non_critical"),
    F("anchor_amount", "Anchor amount raised", "anchor", "inr_cr", mandatory="non_critical"),
    F("anchor_investor_count", "Number of anchor investors", "anchor", "count", mandatory="optional"),
    F("anchor_allocations", "Anchor allocation list", "anchor", "json", mandatory="non_critical",
      help='[{"investor":..,"shares":..}]'),
    # ---------------------------------------------------------------- risks, strengths, objects
    F("key_risks", "Key risk factors", "risk", "json", mandatory="critical", help='["risk 1", "risk 2"]'),
    F("strengths", "Competitive strengths", "risk", "json", mandatory="non_critical"),
    F("objects_of_issue", "Objects of the issue", "risk", "json", mandatory="critical",
      help='[{"purpose":..,"amount_cr":..}]'),
    # ---------------------------------------------------------------- bank inputs (analyst-entered)
    F("proposed_investment", "Proposed bank investment", "internal", "inr_cr", mandatory="critical"),
    F("bank_existing_shares", "Bank's existing shares in issuer", "internal", "shares", mandatory="non_critical",
      help="0 if none"),
    F("acquisition_price", "Acquisition price (after allotment)", "internal", "inr", mandatory="optional",
      help="Needed for the stop-loss trigger; blank until allotment"),
]

BY_KEY: dict[str, FieldDef] = {f.key: f for f in FIELDS}
TABLE_FIELDS = [f for f in FIELDS if f.patterns]
UNIT_LABELS = {
    "inr_cr": "₹ crore", "inr": "₹", "shares": "shares", "pct": "%", "x": "x", "count": "count",
    "text": "text", "date": "date", "json": "list",
}
NUMERIC_UNITS = {"inr_cr", "inr", "shares", "pct", "x", "count"}


def applies(f: FieldDef, issue_type: str) -> bool:
    return f.applies_to in ("all", issue_type)


_ENUM = re.compile(r"^\s*(?:\(?(?:[a-z]|\d{1,2}|[ivx]{1,5})\)|(?:\d{1,2}|[ivx]{1,5})\.)\s+", re.I)


def normalise_label(label: str) -> str:
    s = label.lower().replace("\n", " ").replace("&", " and ")
    s = re.sub(r"[‐‑–—]", "-", s)
    s = re.sub(r"[*#†‡^]+", "", s)
    for _ in range(3):  # leading numbering such as "1.", "(a)", "a)", "ii.", "(iv)"
        stripped = _ENUM.sub("", s)
        if stripped == s:
            break
        s = stripped
    s = re.sub(r"\s+\(?[ivxl]{1,6}\)?$", "", s)  # trailing note reference such as "VI" or "(III)"
    s = re.sub(r"\(\s*[a-z0-9]{1,3}\s*\)\s*$", "", s)  # trailing footnote markers like (1) or (a)
    s = re.sub(r"\s+", " ", s).strip(" :-–")
    return s


def match_table_field(label: str) -> FieldDef | None:
    norm = normalise_label(label)
    if not norm:
        return None
    for f in TABLE_FIELDS:
        if f.matches(norm):
            return f
    return None
