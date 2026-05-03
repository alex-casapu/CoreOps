"""
CoreOps — unified entry point
Runs the Telegram bot and FastAPI dashboard in the same asyncio event loop
so they share the ConnectionManager singleton from shared/events.py.
"""

import asyncio
import importlib.util
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
DASHBOARD = ROOT / "dashboard"

for p in (str(ROOT), str(DASHBOARD)):
    if p not in sys.path:
        sys.path.insert(0, p)

from dotenv import load_dotenv

load_dotenv()

import uvicorn

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)


def _load_dashboard_app():
    """Load dashboard/main.py without polluting the 'main' module name."""
    spec = importlib.util.spec_from_file_location(
        "_coreops_dashboard", DASHBOARD / "main.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_coreops_dashboard"] = mod
    spec.loader.exec_module(mod)
    return mod.app


fastapi_app = _load_dashboard_app()

from bot import main as _bot_main


async def run() -> None:
    config = uvicorn.Config(
        app=fastapi_app,
        host="127.0.0.1",
        port=8000,
        log_level="info",
    )
    server = uvicorn.Server(config)
    await asyncio.gather(server.serve(), _bot_main())


if __name__ == "__main__":
    asyncio.run(run())
