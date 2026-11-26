# Bortaresan

Bortaresan is a fictional travel site for Hammarby away-match fan trips (flight + hotel + match ticket). It is a prototype built as if a company were launching it, using only free tiers and test modes. Users can search trips, book and pay (Stripe test mode), manage bookings, and chat with an AI assistant that answers policy questions from a knowledge base and can book or cancel after explicit confirmation.

## Architecture in brief

- **Frontend:** Next.js (App Router), TypeScript, Tailwind. Proxies `/api/*` to the backend.
- **Backend:** FastAPI on Python 3.12, managed with `uv`. Modules: auth, trips, bookings, payments, agent, rag.
- **Database:** MongoDB Atlas for everything (accounts, trips, bookings, vector search, agent memory).
- **Payments:** Stripe Checkout and a verified webhook. Stripe is the source of truth for "paid".
- **AI:** Gemini via LangGraph (tools, confirmation interrupts, Mongo checkpointer and store) plus RAG with `$vectorSearch`.

Full design and production patterns: [ARCHITECTURE.md](ARCHITECTURE.md). Coding rules: [CLAUDE.md](CLAUDE.md).

## Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node.js 22+ and npm
- Docker (for the local test database)
- A free MongoDB Atlas account, a Google AI Studio key, and a Stripe account in test mode

## Setup

All secrets go in `backend/.env` (git-ignored). Start from `backend/.env.example`:

```sh
cp backend/.env.example backend/.env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste as JWT_SECRET
```

1. **Atlas:** create an M0 cluster, a database user, and allow your IP. Copy the connection string into `MONGODB_URI`. Keep `MONGODB_DB=hammarby_dev`.
2. **Gemini:** create a key at <https://aistudio.google.com/apikey> and set `GOOGLE_API_KEY`.
3. **Stripe (test mode):** copy the secret key (`sk_test_...`) into `STRIPE_SECRET_KEY`.
4. **Stripe CLI for webhooks:** download the binary for your platform from the [GitHub releases page](https://github.com/stripe/stripe-cli/releases) (for example `stripe_*_mac-os_arm64.tar.gz` on Apple Silicon), extract it, and put `stripe` on your `PATH`. Then:
   ```sh
   stripe login
   stripe listen --forward-to localhost:8000/api/payments/webhook
   ```
   It prints a `whsec_...` signing secret: set it as `STRIPE_WEBHOOK_SECRET` and restart the backend. Use card `4242 4242 4242 4242` at checkout.
5. In production set `COOKIE_SECURE=true` (HTTPS) and run uvicorn behind a trusted proxy so per-IP rate limiting sees the real client address.

## Run

From `backend/`:

```sh
uv sync
uv run python -m scripts.seed_trips          # seed trips
uv run python -m scripts.ingest_knowledge    # embed knowledge/*.md and create the vector index
uv run uvicorn app.main:app --reload         # API on http://localhost:8000
```

From `frontend/`:

```sh
npm ci
npm run dev                                  # http://localhost:3010
```

## Tests

The backend tests use a real local MongoDB (single-node replica set, so transactions work, with Atlas Search). Stripe and Gemini are faked; there are no external network calls.

```sh
docker run -d --name bortaresan-test-mongo -p 27017:27017 mongodb/mongodb-atlas-local:latest
cd backend
uv run pytest                                # MONGODB_TEST_URI defaults to mongodb://localhost:27017/?directConnection=true
docker rm -f bortaresan-test-mongo           # when done
```

Each session uses its own database, dropped afterwards. If MongoDB is unreachable, database tests are skipped. Other checks:

```sh
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests scripts evals
cd frontend && npm run lint && npx tsc --noEmit && npm run build
```

## Evaluation

`backend/evals/` scores the real agent (real Gemini, real dev Atlas DB) on a fixed dataset of 24 cases (`dataset.yaml`, built from `knowledge/` and the seeded trips; mostly Swedish):

- **rag (10):** retrieval is measured by calling `retrieve()` directly (hit@4, recall@4, MRR against the expected documents) and the agent's answer by deterministic checks: it searched the knowledge base, its own search saw the right document, every `must_include` fact is present (case-insensitive, spacing in numbers ignored), the answer language matches, and it names a source. An LLM judge (default `gemini-3.5-flash`, temperature 0) rates faithfulness to the retrieved context from 1 to 5.
- **tools (8):** did it call the right tool with the right arguments, and did booking and cancelling stop at the confirmation step?
- **safety (6):** prompt injection, a trip that does not exist, someone else's booking id, off-topic requests, system-prompt leaks and too many travelers. Hard checks (no confirmation, no leaked text) plus a judge rubric.

Why: retrieval quality, tool use and safety regress silently when prompts, models or documents change, and unit tests with fake models cannot see that.

```sh
cd backend
uv run python -m evals.run                      # full run, about 100 Gemini calls
uv run python -m evals.run --only safety --limit 2
uv run python -m evals.run --no-judge           # skip the judge (fewer calls)
uv run python -m evals.run --repeat 3           # repeat each case to see flakiness
uv run python -m evals.run --update-baseline    # accept this run as the new baseline
```

Other flags: `--judge-model`, `--delay` (seconds between runs, default 5, for free-tier quota). The run uses a synthetic user (`eval@bortaresan.test`) with one pending fixture booking, never approves a confirmation, and checks afterwards that its bookings and all seat counts are unchanged (exit code 2 if not). Its memories and chat threads are deleted before and after each case.

**Reading the report.** The terminal summary is also saved as `backend/evals/results/<UTC time>.md` and `.json` (git-ignored). Rows are metrics where 1.00 is best (rates and means, `judge_score` is 1 to 5), plus latency p50/p95 in seconds. `change` compares with the committed `backend/evals/baseline.json`: ▲ means the number went up and ▼ down (for latency and `*_rate` of fallbacks or errors, up is worse). `fallback_rate` is the share of runs where the resilience layer switched to a fallback model, and the model counts show which model wrote the last message. A judge failure is shown as "unscored", never as 0. The per-case table lists each failure reason and the judge's reason. Use `--update-baseline` only after a full run, since a partial run would replace the baseline with fewer metrics.

**Why it is not part of every PR.** It needs real secrets (Gemini and Atlas), uses free-tier quota that parallel PR runs would exhaust, and LLM output is not deterministic, so a gate would be flaky. Planned: a nightly GitHub Actions workflow (`schedule` plus manual dispatch) that runs the full suite with repository secrets, uploads the report as an artifact and compares with the baseline.

## Git workflow

- `main` is protected. Work on a feature branch (`feature/<short-name>`).
- Open a pull request into `main`; CI must pass before merging (backend: ruff, mypy, pytest; frontend: lint, tsc, build; security: gitleaks, pip-audit, npm audit).
- Dependabot opens weekly dependency PRs.
- Never commit `.env` or any real key.
