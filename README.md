<p align="center">
  <img src="frontend/public/offernote-logo.png" alt="offerNote" width="460">
</p>

<p align="center"><b>AI-Powered IPO Note and Investment Working Automation</b><br>
AUreka 2026 · Problem Statement 2 · Team Yukti</p>

---

## The problem

AU Small Finance Bank's Debt Capital Markets team appraises every IPO by hand. An analyst reads a Red Herring Prospectus that can run to several hundred pages, types its restated financials into Excel, and converts every amount between lakh, million and crore. The analyst then checks the anchor allocation, the exchange data and the rating report against each other, applies the bank's Investment Policy, and drafts the Investment Committee note in Word. All of this happens within the few days that an issue stays open for subscription.

The work is slow, and it is hard to trace afterwards. When two documents disagree, the choice between them often lives only in an analyst's head. When a figure is corrected, every ratio, policy check and paragraph that depends on it has to be found and updated by hand.

## Our solution

offerNote takes the IPO documents and produces the four outputs the bank needs: the **IPO Working** in Excel, a draft **IC Note** in Word and PDF, an **Exception Report**, and an **Audit Trail**. Every figure in those outputs links back to the page it came from. Every calculation runs in code, so the arithmetic is exact. Every policy rule is tested with its threshold, the actual value and the evidence behind it.

A reviewer confirms, corrects and approves each output. offerNote prepares the appraisal, and the decision always stays with the people at the bank.

## What we built

| Requirement from UC2 | How offerNote meets it |
|---|---|
| Document ingestion and parsing | Uploads RHPs, anchor files, exchange data, rating reports, price-band ads, policy extracts and exposure summaries. Each file is stored unchanged with its SHA-256 checksum, version, owner, confidentiality and timestamp. Its type, the issuer and the Mainboard or SME classification are detected automatically. Large documents are read in batches of 25 pages, and scanned pages go through OCR. |
| Field extraction with citations | Financial tables are read directly, and an AI model extracts issue terms, capital structure, risks and peers. Every value keeps its unit, period, source page, the figure as printed and a confidence score. An AI value is kept only when its quote appears on the cited page. Missing mandatory fields are flagged and never estimated. |
| Source validation and exceptions | Sources are compared in the official order: RHP, exchange and issuer filings, anchor filing, Investment Policy, then market snapshots. When they disagree, both values go to a reviewer, who chooses one and records the reason. The exception report covers missing fields, conflicts, stale market data, low-confidence values, unsupported calculations and policy breaches. |
| Calculation and policy engine | Margins, growth, CAGR, ROE, ROCE, leverage, P/E, P/B, EV/EBITDA, dilution, free float, anchor concentration and exposure are computed with exact decimal arithmetic, showing the formula and every input. All seven mandatory checks run, together with the issuer, annual and overall exposure limits. Each returns Pass, Fail, Conditional or Manual review, and uncertain inputs always lead to Manual review. |
| IPO Working and IC Note | Generated from reusable templates for any Mainboard or SME IPO. The Excel working includes live formulas. The IC note labels extracted facts, system calculations and AI-written text separately, and cites a page for every material fact. |
| Reviewer workflow and audit | Reviewers comment, correct values with a reason, resolve conflicts, and approve or return notes. A correction creates a new version, updates every dependent figure and marks the note for regeneration. The person who prepared a note cannot approve it. Every action is recorded in an append-only audit trail. |

## How it works

```
Upload ─► Parse and OCR ─► Extract ─► Reconcile ─► Calculate ─► Policy checks ─► IPO Working, IC Note,
                                                                                  Exception Report, Audit Trail
                                        ▲                                                 │
                                        └──────── reviewer corrections and approval ◄────┘
```

The evidence chain runs from the source page to the extracted value, then to the calculation, the policy check, the IC note section and finally the reviewer's approval. Any figure in a finished note can be followed back to the page it came from.

## Security and responsible AI

- **Sign-in and roles.** There is no public sign-up; an administrator creates every account. Passwords are hashed with Argon2id, and sessions use HttpOnly cookies with CSRF protection. Accounts lock after repeated failed logins.
- **Access by clearance.** Each user has a role (analyst, reviewer, viewer or admin) and a clearance level. Documents above a user's clearance stay hidden from them.
- **AI never decides.** The language model reads text and drafts narrative only. It never calculates a figure, chooses between sources or recommends an investment. Any number in AI-written text that is not found in the cited facts is flagged.
- **Confidential data stays inside.** Documents marked confidential are never sent to an external OCR or AI service.
- **Maker-checker.** A policy version must be verified by a reviewer other than the person who drafted it, and the same rule applies to approving an IC note.

## Prototype and bank deployment

| Component | This prototype | Deployment at the bank |
|---|---|---|
| OCR | OpenParser with the PaddleOCR-VL model | An open-source OCR model on the bank's servers |
| Language model | Claude Haiku 5.5 through OpenRouter, using providers that do not store or train on data | An open-weight model hosted inside the bank |
| Database | Neon PostgreSQL | PostgreSQL managed by the bank |
| File storage | Supabase Storage in a private bucket | The bank's encrypted object storage |
| Hosting | Vercel and Render | The bank's data centre or private cloud |

## Technology

**Frontend:** React, TypeScript, Vite, Tailwind CSS and TanStack Query.
**Backend:** Python, FastAPI, SQLAlchemy and Pydantic.
**Documents:** PyMuPDF for PDF text and tables, OpenParser for OCR, openpyxl, python-docx and ReportLab for the outputs.
**Data:** PostgreSQL on Neon and Supabase Storage.
**AI:** Claude Haiku 5.5 through OpenRouter.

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
  requirements.txt
frontend/
  src/             React application
  vercel.json      Vercel build and API routing
render.yaml        Render service definition
```

## Deployment

### Backend on Render

1. In Render, create a **Blueprint** from this repository. It reads `render.yaml` and creates the `offernote-api` web service in Singapore.
2. Enter the secret values Render asks for:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Neon connection string |
| `SUPABASE_S3_ENDPOINT`, `SUPABASE_S3_REGION` | From Supabase, under Storage and then S3 Connection |
| `SUPABASE_S3_ACCESS_KEY_ID`, `SUPABASE_S3_SECRET_ACCESS_KEY` | Supabase S3 access key |
| `OPENPARSER_API_KEY` | OpenParser API key |
| `OPENROUTER_API_KEY` | OpenRouter API key |

The service creates its tables on first start. Its health check is `/api/health`.

### Frontend on Vercel

1. Import the repository in Vercel and set the **Root Directory** to `frontend`.
2. If the Render service URL is not `https://offernote-api.onrender.com`, change it in `frontend/vercel.json`.

Vercel forwards every `/api` request to Render, so the browser treats the website and the API as one site and the sign-in cookie stays secure.

### First administrator

From the `backend` folder, with `DATABASE_URL` set:

```
python -m database.setup --email admin@example.com --name "Admin Name"
```

## Run locally

Backend, from `backend`:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Put the same variables as on Render in `backend/.env`.

Frontend, from `frontend`:

```
npm install
npm run dev
```

Open http://localhost:5173. The development server forwards `/api` to the backend.

## Team

**Krishna Agrawal**, Team Yukti
B.Tech 4th year, Odisha University of Technology and Research, Bhubaneswar
