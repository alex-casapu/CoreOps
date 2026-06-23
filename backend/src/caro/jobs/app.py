"""
Procrastinate App — singleton used by all async jobs.

Worker startup (from project root):
    cd backend && PYTHONPATH=src uv run procrastinate --app=caro.jobs.app.procrastinate_app worker

The DSN is taken from the DATABASE_URL env var (standard postgresql:// format).
"""

from __future__ import annotations

import os
import re

import procrastinate
from procrastinate import PsycopgConnector

# Convert SQLAlchemy async DSN (postgresql+psycopg://...) → plain libpq conninfo.
_raw_dsn = os.environ.get(
    "DATABASE_URL",
    "postgresql://cosai:cosai_dev_password@localhost:5432/cosai_dev",  # pragma: allowlist secret
)
# Strip driver prefix if present (postgresql+psycopg:// → postgresql://)
_dsn = re.sub(r"^postgresql\+\w+://", "postgresql://", _raw_dsn)

# psycopg3 connector (not the deprecated aiopg one): aiopg was dropping the
# worker on transient fetch_job poll timeouts. psycopg3 is the same driver
# SQLAlchemy uses here and is stable on the Windows selector loop.
procrastinate_app = procrastinate.App(
    connector=PsycopgConnector(conninfo=_dsn),
    import_paths=[
        "caro.jobs.memory_extractor",
        "caro.jobs.preference_synthesis",
        "caro.jobs.auto_fetch",
        "caro.jobs.email_monitor",
        "caro.jobs.morning_brief",
        "caro.jobs.embed_note",
        "caro.jobs.vault_autosync",
        "caro.jobs.vault_curator",
    ],
)
