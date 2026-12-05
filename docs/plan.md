# FinSight AI — Personal Finance & ITR Agent

> Working name. An agentic AI system that ingests salary, tax and investment documents, builds a unified financial ledger, and serves two views: an **Investment Dashboard** and an **ITR Preparation** tab.

---

## 1. Vision & Goals

**Problem:** Financial data is scattered across salary slips, Form 16, MF statements, broker reports and crypto exchanges. Getting a single view of net worth, or preparing an ITR, means hours of manual consolidation and reconciliation.

**Goals**
- Upload documents once and get an automatic, reconciled financial ledger
- Portfolio dashboard: net worth, allocation, XIRR, gains
- ITR tab: income heads, old vs new regime comparison, AIS mismatch alerts, schedule-wise data ready for filing
- Natural-language Q&A over your own financial data

**Non-goals (v1)**
- Direct e-filing (needs ERI registration with the Income Tax Department)
- Investment advice or stock recommendations
- Multi-user SaaS (single user first, multi-tenant later)

**Core design principle**
> Agents read, extract, reconcile and explain. **Tax math is deterministic code.** An LLM never computes tax liability.

---

## 2. Architecture

```mermaid
flowchart TD
    A[Document Upload<br/>Payslips, Form 16, CAS, Broker P&L, Crypto CSV, AIS/26AS] --> B[Classifier Agent]
    B --> C[Extractor Agents<br/>one per doc type, Pydantic schemas]
    C --> D[Reconcile Agent<br/>cross-check vs AIS/26AS]
    D -->|mismatch| H[Human Review Queue<br/>LangGraph interrupt]
    H --> D
    D -->|approved| E[(Unified Ledger<br/>Postgres + pgvector)]
    E --> F[Dashboard Tab<br/>Net worth, XIRR, allocation]
    E --> G[Tax Rules Engine<br/>deterministic Python]
    G --> I[ITR Tab<br/>regime compare, schedules, export]
    E --> J[Q&A Agent<br/>text-to-SQL]
    K[Price Feeds<br/>AMFI NAV, NSE/yfinance, CoinGecko] --> E
```

---

## 3. Tech Stack

| Layer | Choice | Why |
|---|---|---|
| Orchestration | **LangGraph** | State, checkpoints, `interrupt()` for human review |
| LLMs | Gemini Flash / Claude (cloud), **Qwen2.5-VL via Ollama** (local mode) | Vision extraction; local mode keeps docs private |
| Backend | FastAPI | Async APIs, file uploads |
| Parsing | `pikepdf`, `pdfplumber`, Docling, pandas | Password PDFs, tables, Excel/CSV |
| Validation | Pydantic v2 | Strict extraction schemas |
| Database | Postgres + pgvector | Ledger plus doc-chunk retrieval |
| Jobs | Celery + Redis | Async extraction, nightly price refresh |
| Frontend | Streamlit (MVP) → Next.js + Recharts (v2) | Fast first, polished later |
| Observability | Langfuse | Traces, cost, latency |
| Evals | pytest + DeepEval | Extraction accuracy and tax-engine correctness |
| Packaging | Docker Compose | One-command local run |

---

## 4. Supported Documents

| Document | Preferred Source | Extraction Approach |
|---|---|---|
| Salary slips | Monthly PDF | Unlock with `pikepdf` → LLM vision → `SalarySlip` |
| Form 16 | Part A + Part B PDF | `pdfplumber` + LLM → `Form16` |
| Mutual funds | **CAS (CAMS/KFintech)** PDF | Parser + LLM fallback → `MFTransaction` |
| Stocks | Broker tradebook / Tax P&L Excel | LLM column mapping → `StockTrade` |
| Crypto | Exchange CSV reports | LLM column mapping → `CryptoTrade` |
| AIS / 26AS | Income tax portal (PDF/JSON) | Parser → `TaxCreditEntry` (source of truth) |

---

## 5. Data Model (Postgres)

| Table | Key Columns |
|---|---|
| `documents` | id, file_hash, doc_type, fy, status, uploaded_at |
| `income_events` | id, doc_id, fy, head (salary/OS/CG), sub_type, amount, tds, date |
| `salary_components` | id, doc_id, month, basic, hra, special_allowance, pf, prof_tax, tds, net_pay |
| `transactions` | id, doc_id, asset_class, symbol/isin, txn_type, units, price, amount, fees, date |
| `holdings` | asset_class, symbol/isin, units, avg_cost, current_price, as_of |
| `capital_gains` | txn_sell_id, lot_buy_id, holding_days, term (ST/LT), gain, fy |
| `deductions` | fy, section, amount, source_doc_id |
| `reconciliation_issues` | id, fy, check_name, expected, actual, diff, status, resolved_by |
| `prices` | symbol/isin, date, price, source |

Every ledger row keeps `doc_id` → **full traceability** from any dashboard number back to the source document.

---

## 6. Agents

### A. Classifier Agent
- **Input:** raw file
- **Output:** `doc_type`, `financial_year`, `confidence`
- Low confidence goes to the human review queue

### B. Extractor Agents (one per doc type)
- Structured output with Pydantic schemas
- Self-check step: totals must add up (e.g., gross − deductions = net pay)
- Retries on validation error, with the error fed back to the LLM

### C. Reconcile Agent
| Check | Rule |
|---|---|
| Salary total | Σ 12 payslips gross ≈ Form 16 gross salary |
| TDS match | Form 16 TDS = 26AS/AIS TDS |
| Missing income | AIS dividends/interest present in ledger |
| Trade completeness | Broker sell trades in AIS present in ledger |
| Duplicates | Same file hash / same transaction twice |

Mismatches create a `reconciliation_issue` and trigger a **LangGraph `interrupt()`** for user approval.

### D. Tax Planner Agent
- Calls the rules engine for both regimes
- Explains the result and highlights unused deductions (old regime)

### E. ITR Prep Agent
- Recommends the ITR form (e.g., capital gains → ITR-2)
- Maps ledger → ITR schedules (Salary, CG, VDA, OS, deductions)
- Produces a filing summary and checklist, exportable as JSON/Excel

### F. Q&A Agent
- Text-to-SQL over the ledger (reuses QuickQuery patterns: schema descriptions + few-shot SQL in pgvector)
- Read-only DB role; returns answer + SQL + chart

---

## 7. Tax Rules Engine (No LLM)

- Pure Python module: `tax_engine/`
- Rates, slabs, rebates, standard deduction, deduction caps and CG rates stored in **versioned YAML per financial year**
  - `rules/fy2025_26.yaml`
  - `rules/fy2026_27.yaml` (Income-tax Act, 2025 / "tax year" regime from April 2026)
- **Verify every value against official sources before encoding. Rules change every Budget.**
- Responsibilities:
  - FIFO lot matching for stocks and MF units
  - Holding-period classification (short vs long term)
  - Grandfathering logic for older equity holdings
  - Crypto/VDA handled in its own schedule with its own restrictions
  - Loss set-off and carry-forward
  - Old vs new regime computation, surcharge, cess, rebate
- Fully unit-tested, including against your own previously filed ITRs

---

## 8. UI

### Tab 1 — Investment Dashboard
- KPI row: Net worth, Total invested, Overall XIRR, Unrealised gain
- Asset allocation donut (Equity / Debt / Crypto / Cash)
- Net worth over time (line)
- Holdings table with per-fund/stock XIRR
- Realised vs unrealised gains (ST/LT split)
- MF overlap view
- Salary trend + tax paid per year

### Tab 2 — ITR
- Financial year selector
- Income by head
- Old vs new regime side-by-side with recommendation
- Reconciliation alerts panel (vs AIS)
- Schedule-wise breakdown + "Explain this number" per figure
- Export: JSON / Excel / PDF summary

### Tab 3 — Documents & Review
- Upload area, processing status, review queue for mismatches and low-confidence extractions

### Chat Panel
- Q&A over your data

---

## 9. Folder Structure

```
finsight-ai/
├── app/
│   ├── api/                # FastAPI routes (upload, ledger, dashboard, itr, chat)
│   ├── agents/
│   │   ├── graph.py        # LangGraph workflow
│   │   ├── classifier.py
│   │   ├── extractors/     # salary_slip.py, form16.py, cas.py, broker.py, crypto.py, ais.py
│   │   ├── reconcile.py
│   │   ├── tax_planner.py
│   │   ├── itr_prep.py
│   │   └── qa_agent.py
│   ├── schemas/            # Pydantic models
│   ├── tax_engine/
│   │   ├── engine.py
│   │   ├── capital_gains.py
│   │   ├── regimes.py
│   │   └── rules/          # fyYYYY_YY.yaml
│   ├── db/                 # SQLAlchemy models, migrations (Alembic)
│   ├── services/           # pdf_unlock.py, prices.py, xirr.py, masking.py
│   └── workers/            # Celery tasks
├── ui/                     # Streamlit (MVP) / Next.js (v2)
├── tests/
│   ├── fixtures/           # anonymised sample docs
│   ├── test_extractors.py
│   ├── test_tax_engine.py
│   └── evals/              # extraction accuracy eval set
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## 10. Security & Privacy

| Risk | Mitigation |
|---|---|
| Sensitive data sent to cloud LLM | **Mask PAN, account numbers, names** before calls; local Ollama mode |
| Data at rest | Postgres encryption + field-level encryption for identifiers |
| PDF passwords | Never stored; asked per upload or held only in memory |
| SQL injection via Q&A | Read-only DB role, query allow-list, row limits |
| Secrets | `.env` only, never committed |
| Future multi-user | Tenant isolation per user; DPDP Act compliance |

---

## 11. Roadmap

### Phase 0 — Setup (Week 1)
- [ ] Repo, Docker Compose (Postgres, Redis, API, UI)
- [ ] Pydantic schemas for all doc types
- [ ] DB models + Alembic migrations
- [ ] Langfuse tracing wired in
- [ ] Collect & anonymise your own sample documents as fixtures

### Phase 1 — Investment Dashboard MVP (Weeks 2–4)
- [ ] Upload API + file hashing (dedupe)
- [ ] Classifier agent
- [ ] CAS extractor (mutual funds)
- [ ] Broker tradebook / P&L extractor (stocks)
- [ ] Crypto CSV extractor
- [ ] Price feeds (AMFI NAV, NSE/yfinance, CoinGecko) + nightly Celery job
- [ ] Holdings + XIRR computation
- [ ] Streamlit dashboard tab
- **Milestone:** upload CAS + broker P&L → see net worth, allocation, XIRR

### Phase 2 — Salary & Tax Engine (Weeks 5–7)
- [ ] PDF unlock service
- [ ] Salary slip + Form 16 extractors
- [ ] Tax rules engine with YAML per FY
- [ ] FIFO capital gains + ST/LT classification
- [ ] Old vs new regime comparison
- [ ] Unit tests against your past ITR numbers
- **Milestone:** correct tax computation for one real FY

### Phase 3 — Reconciliation & ITR Tab (Weeks 8–10)
- [ ] AIS/26AS parser
- [ ] Reconcile agent + issue table
- [ ] LangGraph `interrupt()` human review UI
- [ ] ITR prep agent: form selection + schedule mapping
- [ ] ITR tab + exports (JSON/Excel/PDF)
- **Milestone:** full ITR summary for one FY with zero unexplained AIS mismatches

### Phase 4 — Q&A, Polish & Evals (Weeks 11–12)
- [ ] Q&A agent (text-to-SQL)
- [ ] "Explain this number" traceability
- [ ] Extraction eval set + accuracy dashboard
- [ ] PII masking + local LLM mode
- [ ] README with architecture diagram, demo GIF
- **Milestone:** demo-ready portfolio project

### Phase 5 — Stretch / Productisation
- [ ] Next.js frontend
- [ ] Multi-user / multi-tenant (CA-firm mode: many clients per account)
- [ ] Email inbox ingestion (auto-pick payslips & statements)
- [ ] Tax-saving suggestions & what-if simulator
- [ ] Explore ERI registration for direct filing

---

## 12. Testing & Evaluation

| What | How | Target |
|---|---|---|
| Extraction accuracy | Field-level match vs hand-labelled fixtures | ≥ 98% on numeric fields |
| Classifier | Confusion matrix on sample docs | ≥ 99% |
| Tax engine | Unit tests vs known ITR outputs | 100% match |
| XIRR | Compare with Excel `XIRR()` | Exact to 2 decimals |
| Q&A | Golden question set, SQL execution accuracy | ≥ 90% |
| Cost / latency | Langfuse per document | Track per doc type |

---

## 13. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Broker/AMC formats change | Extraction breaks | LLM column mapping + schema validation + eval alerts |
| Tax rules change yearly | Wrong computation | Versioned YAML, tests per FY, verify against official sources |
| LLM hallucinated numbers | Wrong ledger | Pydantic validation, arithmetic self-checks, reconcile vs AIS, human review |
| Privacy concerns | Users won't trust it | Local mode, masking, clear data policy |
| Scope creep | Never ships | Phase gates; ship Phase 1 before starting Phase 2 |

---

## 14. Disclaimer (for the app)

> This tool assists with organising financial data and preparing tax information. It does not constitute tax or investment advice. Verify all figures before filing, or consult a qualified Chartered Accountant.

---

## Summary

1. **Agents handle the messy parts** (classify, extract, reconcile, explain); **deterministic code handles the money math**.
2. **The unified ledger is the heart.** Every number on both tabs traces back to a source document.
3. **Ship in phases.** Dashboard first (Phase 1), then tax engine, then ITR. Each phase is a usable, demo-able product.
