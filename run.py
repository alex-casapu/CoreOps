"""
CoreOps — unified entry point.

Runs the Telegram bot and the FastAPI dashboard inside the same asyncio
event loop so that shared/events.py's ConnectionManager singleton is truly
shared: broadcasts from the bot reach WebSocket clients without IPC.
"""

import asyncio
import importlib.util
import logging
import signal
import sys
from pathlib import Path

# ── sys.path ──────────────────────────────────────────────────────────────────
# ROOT   → bot, agent, state, tools, shared are all importable
# DASHBOARD → auth, routers, models, ws are importable (dashboard/main.py
#             uses bare imports like "from auth.google import router")
ROOT = Path(__file__).parent.resolve()
DASHBOARD = ROOT / "dashboard"

for _p in (str(ROOT), str(DASHBOARD)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# ── env + logging ─────────────────────────────────────────────────────────────
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

logging.basicConfig(
    format="%(asctime)s %(name)s %(levelname)s  %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("coreops")

# ── FastAPI app ────────────────────────────────────────────────────────────────
import uvicorn  # noqa: E402


def _load_dashboard_app():
    """
    Import dashboard/main.py under the alias '_coreops_dashboard' so it
    doesn't collide with any other module named 'main' on sys.modules.
    """
    spec = importlib.util.spec_from_file_location(
        "_coreops_dashboard", DASHBOARD / "main.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_coreops_dashboard"] = mod
    spec.loader.exec_module(mod)
    return mod.app


fastapi_app = _load_dashboard_app()

# ── Telegram bot ───────────────────────────────────────────────────────────────
from bot import main as _bot_main  # noqa: E402


# ── Main ───────────────────────────────────────────────────────────────────────
async def run() -> None:
    loop = asyncio.get_running_loop()

    # uvicorn
    config = uvicorn.Config(
        app=fastapi_app,
        host="127.0.0.1",
        port=8000,
        log_level="info",
    )
    server = uvicorn.Server(config)
    # We manage signals ourselves; tell uvicorn not to install its own handlers.
    server.install_signal_handlers = lambda: None

    server_task = asyncio.create_task(server.serve(), name="uvicorn")
    bot_task = asyncio.create_task(_bot_main(), name="telegram-bot")

    def _shutdown(sig: signal.Signals) -> None:
        logger.info("Signal %s received — initiating graceful shutdown…", sig.name)
        # uvicorn checks this flag in its serve loop and exits cleanly.
        server.should_exit = True
        # CancelledError propagates through bot.main()'s finally block,
        # which stops polling and shuts down the PTB Application.
        bot_task.cancel()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _shutdown, sig)

    logger.info("CoreOps running — dashboard on 127.0.0.1:8000, bot polling.")
    # return_exceptions=True: if one side crashes, the other still runs its
    # cleanup before we exit.
    results = await asyncio.gather(server_task, bot_task, return_exceptions=True)

    for name, result in zip(("uvicorn", "telegram-bot"), results):
        if isinstance(result, Exception) and not isinstance(result, asyncio.CancelledError):
            logger.error("Task '%s' exited with error: %s", name, result)

    logger.info("CoreOps shutdown complete.")


if __name__ == "__main__":
    asyncio.run(run())
