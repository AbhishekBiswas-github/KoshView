# KoshView

A personal finance and ITR preparation agent: upload salary, tax and investment
documents, get one reconciled ledger. See [docs/plan.md](docs/plan.md).

**Core rule:** LLMs extract, reconcile and explain. Tax math is deterministic Python.

**Status:** Phase 1 (Investment Dashboard). Upload a mutual fund CAS, stock tradebook or
crypto trade export and see invested and current amounts, allocation and holdings. Tax and
the ITR tab come in later phases.

## Run

Install [uv](https://docs.astral.sh/uv/), then from the project folder:

```powershell
uv sync --python 3.12
uv run streamlit run ui/streamlit_app.py
```

The app opens at http://localhost:8501. Press `Ctrl+C` to stop it.

No `.env`, Docker or database server is needed. Data goes to a SQLite file,
`data/finsight.db`, which is created on first run. To use another database, copy
`.env.example` to `.env` and set `DATABASE_URL`.

Docker, Postgres and Redis will be set up at the end of the project.

### Login

Click **Log in** in the sidebar. On first run you create a username and password. Only a salted hash
of the password is stored. The browser then stays logged in, across reloads and
restarts, until you click **Log out**. Anyone who can use that browser can open the
app. If you forget the
password, remove the account (your data is kept) and create a new one:

```powershell
uv run python -m app.services.auth reset
```

The login guards the web page only. It does not encrypt `data/finsight.db`.

## Documents

Upload under **Documents & Review**: pick the document type, choose one file and, for a
protected PDF, enter its password. Files are read on your computer and not kept. Only files
that were added are listed; a failed upload shows an error that disappears after a few seconds.

| File | What is needed |
|---|---|
| Salary slip | Text PDF with "Earnings" and "Deductions" blocks |
| Mutual fund holdings | Groww holdings statement (.xlsx) |
| Stock holdings | Groww stock holdings statement (.xlsx) |
| Mutual fund transactions | Groww transaction history (.xlsx) |
| Mutual funds | CAMS/KFintech **detailed** CAS (PDF), from the date of your first investment |
| Stocks | Broker **tradebook** or order history (CSV or .xlsx), covering all your trades |
| Crypto | Exchange trade export (CSV or .xlsx) with prices in INR |

A file that cannot be read completely adds nothing and says why. Uploading
overlapping statements does not count a trade twice.

A **holdings statement** lists what you own on one date. The latest one for mutual funds
and the latest for stocks replace any transactions of that type on the dashboard. Its
prices are not refreshed; upload a newer statement instead. It has no dates of purchase,
so overall XIRR is not shown, only the XIRR the statement itself reports. With more than
one broker, only the latest statement of each type is counted.

A newer salary slip for the same employer and month replaces the earlier one.

Not supported yet:

- realised P&L reports, NSDL/CDSL and summary CAS, old `.xls` files
- trades priced in USDT or another coin, transfers, staking and airdrops
- bonus shares, splits and other corporate actions (an affected stock shows wrong units)
- F&O and other non-equity rows (skipped)
- deleting an uploaded document

### Column names

Common column names are recognised without any AI. For unfamiliar ones you can set
`ANTHROPIC_API_KEY` in `.env`: only the column **headers** are then sent to Claude to
be matched. Rows are never sent. API calls are billed to your key.

## Prices

Click **Refresh prices** on the dashboard, or schedule this once a day (Task Scheduler):

```powershell
uv run python -m app.services.prices
```

Prices come from AMFI, Yahoo Finance and CoinGecko. Yahoo and CoinGecko are told which
symbols you hold, not how much. XIRR and net worth cover investments only. "Net worth
over time" starts from your first upload; past values are not backfilled.

## API (optional)

The Streamlit app does not need it.

```powershell
uv run uvicorn app.main:app --reload
```

Health check: http://localhost:8000/health. Interactive docs: http://localhost:8000/docs.
The other routes (`/documents`, `/ledger`, `/dashboard`) ask for your app username and
password (HTTP Basic). Create the account in the web app first.

## Tests and linting

```powershell
uv run pytest
uv run ruff check .
uv run black --check .
```

Tests use temporary databases and leave your own data alone.

## Migrations

After changing `app/db/models.py`:

```powershell
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

Review the generated file before applying it.

## Privacy

- Never commit real financial documents, `.env` or PII. Fixtures must be synthetic or anonymised.
- `.gitignore` excludes PDF, CSV and Excel files. To add an anonymised fixture of
  those types, check its contents, then use `git add -f`.
- `.gitignore` does not stop cloud sync tools. Keep real documents out of folders
  synced by OneDrive, Dropbox and the like.

## Disclaimer

This tool assists with organising financial data and preparing tax information. It
does not constitute tax or investment advice. Verify all figures before filing, or
consult a qualified Chartered Accountant.
