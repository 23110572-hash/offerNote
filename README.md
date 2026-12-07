<p align="center">
  <img src="frontend/public/offernote-logo.png" alt="offerNote" width="460">
</p>

<p align="center"><b>AI-Powered IPO Note and Investment Working Automation</b><br>
AUreka 2026 · Problem Statement 2 · Team Yukti</p>

<p align="center"><a href="https://officenote-kappa.vercel.app/">Live prototype</a></p>

---

## The problem

AU Small Finance Bank's Debt Capital Markets team appraises every IPO by hand. An analyst reads a Red Herring Prospectus that can run to several hundred pages, types its restated financials into Excel and converts every amount between lakh, million and crore. The analyst then checks the anchor allocation, the exchange data and the rating report against each other, applies the bank's Investment Policy and drafts the Investment Committee note in Word. All of this has to be finished in the few days that an issue stays open for subscription.

The work is slow, and it is hard to trace afterwards. When two documents disagree, the choice between them often lives only in an analyst's head. When a figure is corrected, every ratio, policy check and paragraph that depends on it has to be found and updated by hand.

## Our solution

offerNote takes the IPO documents and produces the four outputs the bank needs: the **IPO Working** in Excel, a draft **IC Note** in Word and PDF, an **Exception Report** and an **Audit Trail**. Every figure in those outputs links back to the page it came from. Every calculation runs in code, so the arithmetic is exact. Every policy rule is tested with its threshold, the actual value and the evidence behind it.

A reviewer confirms, corrects and approves each output. offerNote prepares the appraisal, and the decision always stays with the people at the bank.

## What we built

| Requirement from UC2 | How offerNote meets it |
|---|---|
| Document ingestion and parsing | offerNote accepts RHPs, anchor files, exchange data, rating reports, price-band advertisements, policy extracts and exposure summaries. Each file is stored unchanged with its SHA-256 checksum, version, owner, confidentiality and timestamp. The document type, the issuer and the Mainboard or SME classification are detected automatically. Large documents are read in batches of 25 pages, and scanned pages go through OCR. |
| Field extraction with citations | Financial tables are read directly, and a language model extracts issue terms, capital structure, risks and peers. Every value keeps its unit, period, source page, the figure as printed and a confidence score. A value from the language model is kept only when its quote appears on the cited page. Missing mandatory fields are flagged and never estimated. |
| Source validation and exceptions | Sources are compared in the official order: the RHP first, then exchange and issuer filings, the anchor filing, the Investment Policy and market snapshots. When they disagree, both values go to a reviewer, who chooses one and records the reason. The exception report covers missing fields, conflicts, stale market data, low-confidence values, unsupported calculations and policy breaches. |
| Calculation and policy engine | Margins, growth, CAGR, ROE, ROCE, leverage, P/E, P/B, EV/EBITDA, dilution, free float, anchor concentration and exposure are computed with exact decimal arithmetic, together with the formula and every input. All seven mandatory checks run, along with the issuer, annual and overall exposure limits. Each check returns Pass, Fail, Conditional or Manual review, and an uncertain input always leads to Manual review. |
| IPO Working and IC Note | Both are generated from reusable templates that fit any Mainboard or SME IPO. The Excel working includes live formulas. The IC note labels extracted facts, system calculations and AI-written text separately, and it cites a page for every material fact. |
| Reviewer workflow and audit | Reviewers comment, correct values with a reason, resolve conflicts, and approve or return notes. A correction creates a new version, updates every dependent figure and marks the note for regeneration. The person who prepared a note cannot approve it, and every action is recorded in an append-only audit trail. |

## How it works

```
Upload ─► Parse and OCR ─► Extract ─► Reconcile ─► Calculate ─► Policy checks ─► IPO Working, IC Note,
                                        ▲                                         Exception Report, Audit Trail
                                        │                                                 │
                                        └──────── reviewer corrections and approval ◄────┘
```

The evidence chain runs from the source page to the extracted value, then to the calculation, the policy check, the IC note section and finally the reviewer's approval. Any figure in a finished note can be followed back to the page it came from.

## Architecture

```
Analyst · Reviewer · Admin
          │
          ▼
React web application ── Vercel
          │  /api
          ▼
FastAPI backend ── Render
  ├─ Ingestion and OCR       ├─ Policy engine
  ├─ Extraction              ├─ Report generator
  ├─ Reconciliation          ├─ Review and audit
  └─ Calculation             └─ Sign-in and access control
          │
          ├─► Neon PostgreSQL       facts, versions, policies, audit trail
          ├─► Supabase Storage      original documents and generated reports
          ├─► OpenParser OCR        scanned pages
          └─► Claude Haiku 5.5      text extraction and narrative drafting
```

offerNote is one modular backend service. The web application reaches it through its own domain, so the sign-in cookie never crosses to another site. The language model only reads text and drafts narrative; every number is calculated in Python. Investment Policy thresholds are stored as versioned rules, so the bank can change them without changing the software. Original files are never overwritten, and every correction is saved as a new version.

## Security and responsible AI

- **Sign-in and roles.** There is no public sign-up, because an administrator creates every account. Passwords are hashed with Argon2id, sessions use secure HttpOnly cookies with CSRF protection, and accounts lock after repeated failed logins.
- **Access by clearance.** Each user has a role (analyst, reviewer, viewer or admin) and a clearance level. Documents above a user's clearance stay hidden from them.
- **The AI never decides.** The language model reads text and drafts narrative only. It never calculates a figure, chooses between sources or recommends an investment. Any number in AI-written text that is not found in the cited facts is flagged for the reviewer.
- **Confidential data stays inside.** Documents marked confidential are never sent to an external OCR or AI service.
- **Maker-checker.** A policy version must be verified by a reviewer other than the person who drafted it, and the same rule applies to approving an IC note.

## Prototype and bank deployment

| Component | This prototype | Deployment at the bank |
|---|---|---|
| OCR | OpenParser with the PaddleOCR-VL model | An open-source OCR model on the bank's own servers |
| Language model | Claude Haiku 5.5 through OpenRouter, limited to providers that do not store or train on data | An open-weight model hosted inside the bank |
| Database | Neon PostgreSQL | PostgreSQL managed by the bank |
| File storage | Supabase Storage in a private bucket | The bank's encrypted object storage |
| Hosting | Vercel and Render | The bank's data centre or private cloud |

Running the OCR engine and the language model inside the bank means that no document leaves its network, so confidential material such as the full Investment Policy can be processed as well.

## Technology

| Layer | Tools |
|---|---|
| Web application | React, TypeScript, Vite, Tailwind CSS, TanStack Query |
| Backend | Python, FastAPI, SQLAlchemy, Pydantic |
| Documents | PyMuPDF, OpenParser OCR, openpyxl, python-docx, ReportLab |
| Data | Neon PostgreSQL, Supabase Storage |
| Language model | Claude Haiku 5.5 through OpenRouter |

## Repository structure

```
backend/
  app/
    domain/        field dictionary, extraction, reconciliation, calculations, policy rules, exceptions
    processing/    batch parsing and OCR
    reports/       IPO Working, IC Note, Exception Report and Audit Trail writers
    routers/       REST API
    services/      extraction and analysis pipeline
  database/
    connection.py  database engine and session
    models.py      all tables
    schema.sql     PostgreSQL schema
    setup.py       creates the tables and the first administrator
frontend/
  src/             React web application
```

## Team

**Krishna Agrawal**, Team Yukti
B.Tech 4th year, Odisha University of Technology and Research, Bhubaneswar
