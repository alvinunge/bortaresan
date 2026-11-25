# CLAUDE.md

## Planning

- Use Opus 5.5 as a senior engineer: plan how each task should be done, then hand the coding out to sub-agents running Sonnet 5.5.
- For anything beyond very simple tasks, always include one sub-agent that checks security and tests.
- Use only as many sub-agents as the task needs.

## Code

- Put a short, concise comment above every function explaining what it does.
- Keep code efficient. Always check whether it can be simplified, so there's no duplicated work and no unnecessary code.

## Stack

- Frontend: Next.js with TypeScript and React.
- Backend: Python with FastAPI.
- Database: MongoDB Atlas, for all data (accounts, trips, bookings, RAG, agent memory).
- Payments: Stripe in test mode.
- AI: Google Gemini (free tier) with LangGraph.
- Full design and production patterns: see [ARCHITECTURE.md](ARCHITECTURE.md).

## Mindset

Build as if a company is launching and scaling this app, but use only free tiers and test modes.
