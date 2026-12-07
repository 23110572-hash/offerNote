"""Automatic document classification and issuer detection.

Suggestions only: the analyst can change any of them afterwards, and every change is audited.
"""

import re

from database.models import Confidentiality, DocumentType

# Order matters: the first match wins.
NAME_RULES: list[tuple[DocumentType, tuple[str, ...]]] = [
    (DocumentType.output_template, ("template", "sample")),
    (DocumentType.previous_note, ("ic note", "ic_note", "icnote", "previous note", "investment note")),
    (DocumentType.rhp, ("rhp", "red herring", "red_herring", "prospectus", "drhp", "offer document")),
    (DocumentType.investment_policy, ("investment policy", "investment_policy", "policy")),
    (DocumentType.exposure_summary, ("exposure", "cme")),
    (DocumentType.anchor_allocation, ("anchor",)),
    (DocumentType.rating_rationale, ("rating", "rationale", "crisil", "icra", "care ratings", "india ratings")),
    (DocumentType.price_band_ad, ("price band", "price_band", "priceband", "advert", "financial express", "jansatta", "newspaper")),
    (DocumentType.market_snapshot, ("subscription", "chittorgarh", "investorgain", "snapshot")),
    (DocumentType.exchange_issue_info, ("nse", "bse", "issue information", "issue_information", "issue info", "ipo info", "parameters")),
]
TEXT_RULES: list[tuple[DocumentType, tuple[str, ...]]] = [
    (DocumentType.rhp, ("red herring prospectus", "draft red herring prospectus")),
    (DocumentType.rating_rationale, ("rating rationale", "rating action", "ratings assigned")),
    (DocumentType.anchor_allocation, ("anchor investor", "allocation to anchor")),
    (DocumentType.price_band_ad, ("price band", "bid / offer opens", "bid/offer opens")),
    (DocumentType.investment_policy, ("investment policy",)),
    (DocumentType.exposure_summary, ("capital market exposure",)),
]
DEFAULT_OWNER = {
    DocumentType.rhp: "Issuer / BRLMs (SEBI filing)",
    DocumentType.exchange_issue_info: "NSE / BSE",
    DocumentType.anchor_allocation: "Issuer / exchange filing",
    DocumentType.rating_rationale: "Credit rating agency",
    DocumentType.price_band_ad: "Newspaper advertisement",
    DocumentType.market_snapshot: "Public market data snapshot",
    DocumentType.investment_policy: "AU Bank (redacted extract)",
    DocumentType.exposure_summary: "AU Bank Treasury",
    DocumentType.output_template: "AU Bank DCM",
    DocumentType.previous_note: "AU Bank DCM",
    DocumentType.other: "Not specified",
}
INTERNAL_TYPES = {DocumentType.investment_policy, DocumentType.exposure_summary, DocumentType.previous_note,
                  DocumentType.output_template}


def classify(file_name: str, first_pages_text: str = "") -> DocumentType:
    name = re.sub(r"[_\-.]+", " ", file_name.lower())
    for doc_type, words in NAME_RULES:
        if any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", name) for w in words):
            return doc_type
    text = (first_pages_text or "").lower()
    for doc_type, words in TEXT_RULES:
        if any(w in text for w in words):
            return doc_type
    return DocumentType.other


def default_confidentiality(doc_type: DocumentType) -> Confidentiality:
    return Confidentiality.internal if doc_type in INTERNAL_TYPES else Confidentiality.public


_ISSUER = re.compile(r"^\s*([A-Z][A-Z0-9&.,'()\- ]{2,90}?\s(?:PRIVATE\s+)?LIMITED)\s*$", re.M)
_NOT_ISSUER = ("BOOK RUNNING", "REGISTRAR", "LEAD MANAGER", "CAPITAL MARKETS", "SECURITIES", "STOCK EXCHANGE",
               "LINK INTIME", "KFIN", "BIGSHARE", "NATIONAL STOCK", "BSE LIMITED", "DEPOSITORY")


def detect_issuer(pages: list[tuple[int, str]]) -> tuple[str, int, str] | None:
    """Issuer name from the RHP cover: the first all-caps line ending in LIMITED that is not an intermediary."""
    for number, text in pages[:3]:
        for m in _ISSUER.finditer(text or ""):
            name = re.sub(r"\s+", " ", m.group(1)).strip()
            if any(x in name for x in _NOT_ISSUER) or len(name.split()) < 2:
                continue
            excerpt = re.sub(r"\s+", " ", text[max(0, m.start() - 60): m.end() + 120]).strip()
            return name.title().replace(" Of ", " of ").replace(" And ", " and "), number, excerpt
    return None


_SME = re.compile(r"\b(sme platform|nse emerge|emerge platform|bse sme|sme exchange|sme ipo|chapter ix of the sebi)\b", re.I)


def detect_issue_type(pages: list[tuple[int, str]]) -> tuple[str, int, str]:
    for number, text in pages[:12]:
        m = _SME.search(text or "")
        if m:
            excerpt = re.sub(r"\s+", " ", text[max(0, m.start() - 80): m.end() + 80]).strip()
            return "sme", number, excerpt
    return "mainboard", pages[0][0] if pages else 1, "No SME platform reference on the first pages"
