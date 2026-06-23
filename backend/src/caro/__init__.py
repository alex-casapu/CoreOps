import asyncio
import sys

# On Windows the default asyncio loop is ProactorEventLoop, which psycopg (async)
# and aiopg cannot use. Force the SelectorEventLoop policy before any event loop
# is created. This runs on import of any caro.* module, so it covers the
# FastAPI app, the Procrastinate worker, and Alembic migrations.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def main() -> None:
    print("Hello from caro-backend!")
