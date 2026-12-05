# KoshView

Agentic personal finance and ITR assistant for India (formerly FinSight AI). It ingests salary, tax and
investment documents, builds one ledger in Postgres, and serves an Investment
Dashboard and an ITR Preparation tab. Single user in v1. No direct e-filing and no
investment advice. The full plan is in `docs/plan.md`; ship one phase at a time
(section 11).

## Core rule

**LLMs extract, reconcile and explain. Tax math is deterministic Python only.**

- An LLM never computes tax liability, capital gains, XIRR or any ledger total.
- Tax logic lives in `app/tax_engine/`, which must not import any LLM or agent code.
- Rates, slabs and caps live in `app/tax_engine/rules/fyYYYY_YY.yaml`. Verify each
  value against official sources before adding it. Never fill one in from memory.
- Every ledger row traces back to a source document (`doc_id`).

## Tech stack

| Layer | Choice |
|---|---|
| Orchestration | LangGraph |
| LLMs | Gemini Flash / Claude (cloud), Qwen2.5-VL via Ollama (local) |
| Backend | FastAPI |
| Parsing | pikepdf, pdfplumber, Docling, pandas |
| Validation | Pydantic v2 |
| Database | SQLite for now (Postgres + pgvector later), SQLAlchemy 2.0, Alembic |
| Jobs | Celery + Redis (deferred with Docker) |
| Frontend | Streamlit (MVP), then Next.js + Recharts |
| Observability | Langfuse |
| Evals | pytest + DeepEval |
| Packaging | Docker Compose (deferred) |

Dependencies are added in the phase that first needs them.

**Docker is deferred until the end of the project** (this overrides `docs/plan.md`).
Everything must run locally with `uv run streamlit run ui/streamlit_app.py`: no
Docker, Postgres or Redis. Keep the code portable to Postgres.

## Folder structure

```
app/
  main.py, config.py
  api/            FastAPI routes (upload, ledger, dashboard, itr, chat, health)
  agents/         graph, classifier, extractors/, reconcile, tax_planner, itr_prep, qa_agent
  schemas/        Pydantic models
  tax_engine/     engine, capital_gains, regimes, rules/
  db/             SQLAlchemy models, Alembic migrations
  services/       pdf_unlock, prices, xirr, masking
  workers/        Celery tasks
ui/               Streamlit (MVP) / Next.js (v2)
tests/            tests, fixtures/ (anonymised only), evals/
```

## Coding conventions

- Python 3.11+ syntax; local development and Docker use 3.12.
- Type hints on every function signature.
- Pydantic v2 for all external and extracted data.
- Money, units and prices are `Decimal`, never `float`. Use the `ExactDecimal` column
  type; on SQLite it stores text, so sum and compare in Python, not in SQL.
- Financial year is a string such as `2025-26`.
- Format with `black`, lint with `ruff`, test with `pytest`.
- A model change needs an Alembic migration.

```
uv sync
uv run streamlit run ui/streamlit_app.py
uv run pytest
uv run ruff check .
uv run black --check .
```

## Security

- **Never commit real financial documents, `.env` or PII** (names, PAN, Aadhaar,
  account or folio numbers), including in tests, fixtures, logs and commit messages.
- Fixtures must be synthetic or anonymised.
- Schemas and database store identifiers masked (last 4 characters only).
- Mask PAN, account numbers and names before any cloud LLM call.
- Never store PDF passwords.
- Secrets come from `.env` only.
- The Q&A agent uses a read-only database role with row limits.
