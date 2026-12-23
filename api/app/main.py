from contextlib import asynccontextmanager

import jwt
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from . import jobs, startup
from .config import get_settings
from .db import engine, prepare_sqlite
from .errors import validation_handler
from .realtime import hub
from .routers import (
    appointments,
    arrival,
    auth,
    billing,
    booking_setup,
    checkin,
    checkout,
    claims,
    clinical_summary,
    consultations,
    conversations,
    documents,
    expected,
    messages,
    mfa,
    patients,
    portal,
    practice_answers,
    practice_messages,
    prepare,
    readiness,
    referrals,
    repeats,
    results,
    signup,
    staff,
    tasks,
    visit_flow,
    visits,
    waitlist,
)

# localhost and private network addresses (home and office Wi-Fi), any port.
LAN_ORIGINS = (r"^https?://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+"
               r"|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$")


@asynccontextmanager
async def lifespan(_: FastAPI):
    startup.check()
    # Quick-look mode with SQLite creates tables automatically. PostgreSQL
    # databases are managed by Alembic migrations: `alembic upgrade head`.
    if engine.url.get_backend_name() == "sqlite":
        prepare_sqlite()
    stop_jobs = jobs.start_thread() if get_settings().run_jobs else None
    yield
    if stop_jobs:
        stop_jobs()


app = FastAPI(
    lifespan=lifespan,
    title="MediFlow Practice API",
    version="0.1.0",
    description="Practice management API: patients, appointments, queue and patient portal.",
)

app.add_exception_handler(RequestValidationError, validation_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_origin_regex=LAN_ORIGINS if get_settings().cors_allow_lan else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth, staff, patients, appointments, checkin, consultations, billing, documents, results, signup,
          portal, visits, tasks, messages, claims, booking_setup, waitlist, prepare, readiness, conversations,
          practice_answers, visit_flow, arrival, clinical_summary, referrals, mfa,
          practice_messages, checkout, repeats, expected):
    app.include_router(r.router)
app.include_router(conversations.portal_router)


@app.get("/health", tags=["ops"])
def health():
    return {"status": "ok"}


@app.websocket("/ws/queue")
async def queue_socket(ws: WebSocket, token: str):
    """Live queue for reception and doctors. Browsers can't set headers on
    WebSockets, so the staff token comes as a query parameter."""
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        await ws.close(code=4401)
        return
    if payload.get("scope"):  # patients, and links to get ready for a visit
        await ws.close(code=4403)
        return
    practice_id = payload["practice_id"]
    await hub.connect(practice_id, ws)
    try:
        while True:
            await ws.receive_text()  # keep-alive pings from the client
    except WebSocketDisconnect:
        hub.disconnect(practice_id, ws)
