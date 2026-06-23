"""
Dev server launcher for Windows.

Two jobs:
1. uvicorn forces a ProactorEventLoop on Windows, but Procrastinate's aiopg
   connector (opened in the FastAPI lifespan) needs a SelectorEventLoop. We
   create the selector loop ourselves and pass loop="none" so uvicorn uses it.
2. Put BOTH the backend root and backend/src on sys.path, so `caro` (under src)
   and `mcp_servers` (under backend root) both import — the canonical dev.sh
   uses PYTHONPATH=src:. for the same reason.

Importing caro sets WindowsSelectorEventLoopPolicy before the loop is created.

Run from anywhere:  python backend/scripts/run_dev_server.py
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import sys

_BACKEND = pathlib.Path(__file__).resolve().parent.parent  # backend/
for _p in (str(_BACKEND / "src"), str(_BACKEND)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# pydantic-settings loads `.env` relative to the CWD. Background launches may
# start from the repo root, so chdir to backend/ to pick up backend/.env
# (GOOGLE_CLIENT_ID, OPENROUTER_API_KEY, …). Without this they read as empty.
os.chdir(_BACKEND)

import uvicorn  # noqa: E402

import caro  # noqa: E402,F401  — sets WindowsSelectorEventLoopPolicy on import


def main() -> None:
    config = uvicorn.Config(
        "caro.main:app",
        host="127.0.0.1",
        port=8000,
        loop="none",  # do not let uvicorn override our selector loop
        log_level="info",
    )
    server = uvicorn.Server(config)
    loop = asyncio.new_event_loop()  # SelectorEventLoop (policy set via caro)
    asyncio.set_event_loop(loop)
    loop.run_until_complete(server.serve())


if __name__ == "__main__":
    main()
