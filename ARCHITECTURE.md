# Architecture: Hammarby Away-Trip Booking (prototype)

A travel site for fan trips to Hammarby away matches (flight + hotel + match ticket).
It is not deployed publicly, but it is built as if a company were launching and scaling it.
Every service runs on a free tier or in test mode.

## Stack

| Layer | Choice | Free option used |
|---|---|---|
| Frontend | Next.js (App Router) + TypeScript + React | local |
| Backend | Python 3.12 + FastAPI, managed with `uv` | local |
| Database | MongoDB Atlas (one database for all data) | M0 free cluster |
| Payments | Stripe Checkout + webhooks | test mode |
| LLM + embeddings | Google Gemini via `langchain-google-genai` | AI Studio free tier |
| Agent | LangGraph with MongoDB checkpointer + store | — |
| CI | GitHub Actions | free |

The frontend proxies `/api/*` to FastAPI (Next.js rewrites), so the browser only sees one origin and auth cookies stay simple.

## Repository layout

```
frontend/            Next.js app
backend/
  app/
    main.py          FastAPI app + router registration
    config.py        settings from env (pydantic-settings)
    db.py            async MongoDB client (pymongo AsyncMongoClient), indexes
    auth/            signup, login, logout, me, profile, password change
    trips/           list/search/detail
    bookings/        create, list, cancel
    payments/        Stripe Checkout session + webhook
    agent/           LangGraph graph, tools, memory
    rag/             ingestion + retrieval
  scripts/           seed_trips.py, ingest_knowledge.py
  tests/
knowledge/           Markdown docs the chatbot answers from (policies, FAQ)
.github/workflows/   CI
```

## Data model (MongoDB collections)

- `users`: email (unique), password_hash (argon2), name, home_airport, created_at
- `trips`: match (opponent, venue, kickoff), departure_airport, flight info, hotel, price_sek, seats_total, seats_available
- `bookings`: user_id, trip_id, travelers, total_sek, status (`pending` → `paid` → `cancelled`/`refunded`), stripe_session_id, idempotency_key (unique), created_at
- `knowledge_chunks`: text, source, embedding (Atlas Vector Search index)
- `checkpoints` / `checkpoint_writes`: LangGraph short-term memory (one thread per chat session)
- `memories`: LangGraph long-term store (namespace = user_id)

## Key production patterns

- **No overbooking:** seats are reserved with one atomic conditional update (`seats_available >= n` → `$inc: -n`) inside a transaction with the booking insert.
- **Idempotency:** booking creation takes an `Idempotency-Key` header, so a double submit never creates two bookings or charges twice.
- **Stripe is the source of truth:** a booking only becomes `paid` from the verified `checkout.session.completed` webhook, never from the browser redirect. Unpaid reservations expire and release their seats.
- **No card data stored:** Stripe Checkout handles cards (PCI scope stays with Stripe).
- **Auth:** argon2 password hashing, JWT in an httpOnly, SameSite cookie, rate-limited login.
- **Config:** all secrets come from `.env` (never committed); `.env.example` documents them.
- **Schema validation and indexes** are created on startup.

## AI agent (LangGraph)

A cyclic graph:

```
START → load_memory → agent ⇄ tools → END
                         │
                         └─ (before book/cancel) interrupt → user confirms → tools
```

- **agent**: Gemini with tools bound. It loops agent → tools → agent until it can answer.
- **Tools**: `search_knowledge_base` (RAG), `search_trips`, `get_trip`, `get_my_bookings`, `create_booking` (returns a Stripe payment link), `cancel_booking`, `save_user_memory`.
- **Human-in-the-loop**: the graph interrupts before `create_booking` and `cancel_booking` so the user must confirm.
- **Short-term memory**: `MongoDBSaver` checkpointer keyed by `thread_id`.
- **Long-term memory**: `MongoDBStore` keyed by user; facts like preferred airport are loaded into the system prompt at the start of each turn.
- **RAG**: Markdown in `knowledge/` is chunked, embedded with Gemini embeddings and stored in `knowledge_chunks`, then searched with Atlas `$vectorSearch`.
- Tools act as the logged-in user only; the user id comes from the session, never from the model.
- Responses stream to the frontend over Server-Sent Events.

## Environments and workflow

- Environments: `dev` (local) and `ci`, with separate databases on the same Atlas cluster (`hammarby_dev`, `hammarby_test`). A real launch would add `staging` and `prod` with their own clusters and live Stripe keys.
- Git flow: `main` is protected; work happens on feature branches and merges through pull requests that must pass CI.
- CI (GitHub Actions) on every PR:
  - backend: ruff lint, mypy, pytest (with a MongoDB service container)
  - frontend: eslint, `tsc --noEmit`, build
  - security: dependency audit (`pip-audit`, `npm audit`), secret scanning (gitleaks)
- Dependabot keeps dependencies updated.

## Build phases

1. Backend core: config, db, auth, trips, bookings, payments, seed data.
2. In parallel: frontend, and agent + RAG.
3. Security review, tests and the CI pipeline.
