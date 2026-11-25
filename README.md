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
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests scripts
cd frontend && npm run lint && npx tsc --noEmit && npm run build
```

## Git workflow

- `main` is protected. Work on a feature branch (`feature/<short-name>`).
- Open a pull request into `main`; CI must pass before merging (backend: ruff, mypy, pytest; frontend: lint, tsc, build; security: gitleaks, pip-audit, npm audit).
- Dependabot opens weekly dependency PRs.
- Never commit `.env` or any real key.
