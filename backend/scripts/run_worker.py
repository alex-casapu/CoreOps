"""
Procrastinate worker launcher.

Starts the worker on **ALL** queues — never a hand-typed subset. This is the
canonical way to run the worker so background features (memory, vault embed,
vault autosync, proactive email_monitor, auto_fetch) can never silently stop
because someone launched with `--queues=memory`. Any future queue is covered
automatically.

Also handles the same env/path setup as run_dev_server.py:
- backend/src and backend/ on sys.path (caro + mcp_servers)
- chdir to backend/ so backend/.env is loaded
- import caro first → WindowsSelectorEventLoopPolicy before the loop is created
  (aiopg needs the selector loop on Windows)

Run from anywhere:  python backend/scripts/run_worker.py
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
os.chdir(_BACKEND)

import structlog  # noqa: E402

import caro  # noqa: E402,F401  — sets WindowsSelectorEventLoopPolicy on import
from caro.jobs.app import procrastinate_app  # noqa: E402

logger = structlog.get_logger(__name__)


async def _main() -> None:
    async with procrastinate_app.open_async():
        # No queues= → consume ALL queues (current and future). This is the
        # whole point of this launcher: no subset can be accidentally selected.
        logger.info("worker.starting", queues="ALL")
        await procrastinate_app.run_worker_async()


if __name__ == "__main__":
    asyncio.run(_main())
