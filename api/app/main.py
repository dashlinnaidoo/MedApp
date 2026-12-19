from contextlib import asynccontextmanager

import jwt
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .db import Base, engine
from .realtime import hub
from .routers import (
    appointments,
    auth,
    billing,
    checkin,
    consultations,
    documents,
    patients,
    portal,
    results,
    staff,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Quick-look mode with SQLite creates tables automatically. PostgreSQL
    # databases are managed by Alembic migrations: `alembic upgrade head`.
    if engine.url.get_backend_name() == "sqlite":
        Base.metadata.create_all(engine)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="MediFlow Practice API",
    version="0.1.0",
    description="Practice management API: patients, appointments, queue and patient portal.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth, staff, patients, appointments, checkin, consultations, billing, documents, results, portal):
    app.include_router(r.router)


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
    if payload.get("scope") == "patient":
        await ws.close(code=4403)
        return
    practice_id = payload["practice_id"]
    await hub.connect(practice_id, ws)
    try:
        while True:
            await ws.receive_text()  # keep-alive pings from the client
    except WebSocketDisconnect:
        hub.disconnect(practice_id, ws)
