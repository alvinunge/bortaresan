import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.router import router as agent_router
from app.agent.setup import init_agent
from app.auth.router import router as auth_router
from app.bookings.router import router as bookings_router
from app.config import get_settings
from app.db import create_client, ensure_indexes
from app.errors import ServiceError
from app.payments.router import router as payments_router
from app.payments.service import sweep_forever
from app.trips.router import router as trips_router


# Opens the Mongo client, builds the agent graph once, ensures indexes, runs the expiry sweeper.
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    client = create_client()
    app.state.db = client[get_settings().mongodb_db]
    await ensure_indexes(app.state.db)
    agent_client = await init_agent(app, app.state.db)
    sweeper = asyncio.create_task(sweep_forever(app.state.db))
    try:
        yield
    finally:
        sweeper.cancel()
        agent_client.close()
        await client.close()


app = FastAPI(title="Bortaresan API", lifespan=lifespan)

if get_settings().cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# Converts domain errors into JSON error responses.
@app.exception_handler(ServiceError)
async def service_error_handler(_: Request, exc: ServiceError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


api = APIRouter(prefix="/api")


# Liveness check (no database access).
@api.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


for r in (auth_router, trips_router, bookings_router, payments_router, agent_router):
    api.include_router(r)
app.include_router(api)
