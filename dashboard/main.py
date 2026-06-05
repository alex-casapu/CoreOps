import os
import sys
from pathlib import Path

# Rende "shared" importabile quando uvicorn parte dalla directory dashboard/
sys.path.insert(0, str(Path(__file__).parent.parent))

from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

load_dotenv()

from auth.google import router as auth_router
from auth.jwt import verify_token
from models.db import init_db
from routers import agents, deployments, metrics, processes
from ws.feed import ws_feed

_PUBLIC_PREFIXES = ("/auth/", "/ws/")
_PUBLIC_PATHS = {"/health", "/docs", "/openapi.json", "/redoc"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(title="CoreOps Dashboard API", lifespan=lifespan, redirect_slashes=False)


class JWTMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if (
            request.method == "OPTIONS"
            or path in _PUBLIC_PATHS
            or any(path.startswith(p) for p in _PUBLIC_PREFIXES)
        ):
            return await call_next(request)

        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)

        payload = verify_token(auth[7:])
        if payload is None:
            return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)

        request.state.user = payload
        return await call_next(request)


# Order matters: CORS outermost (added last), JWT inner (added first)
app.add_middleware(JWTMiddleware)
_cors_origins = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", os.getenv("DASHBOARD_URL", "")).split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(metrics.router, prefix="/api/metrics", tags=["metrics"])
app.include_router(processes.router, prefix="/api/processes", tags=["processes"])
app.include_router(deployments.router, prefix="/api/deployments", tags=["deployments"])
app.include_router(agents.router, prefix="/api/agents", tags=["agents"])


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws/feed")
async def websocket_feed(websocket: WebSocket, token: str = None):
    payload = verify_token(token) if token else None
    if payload is None:
        await websocket.close(code=4001)
        return
    await ws_feed(websocket)
