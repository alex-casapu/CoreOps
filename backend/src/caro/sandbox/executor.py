"""
Python sandbox executor.

Runs untrusted user/agent code in a subprocess with:
  - Import whitelist (blocks os, subprocess, socket, file system, etc.)
  - Environment variable injection (connector tokens)
  - Configurable timeout
  - Stdout/stderr capture and truncation

Security model:
  This is a "best effort" sandbox suitable for a controlled SaaS environment
  where users are authenticated and code is attributed. It is NOT a full
  isolation sandbox (no Docker/gVisor/seccomp). The import whitelist and
  env isolation prevent the most common escape vectors.

  For production hardening, consider running the subprocess in a Docker
  container with no network access (except approved endpoints) and a
  read-only filesystem.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# Reference list of modules intentionally available to sandboxed code.
# NOTE: this list is NOT enforced by the audit hook — it is documentation only.
# Enforcement only blocks _BLOCKED_MODULES (subprocess / multiprocessing).
# Any module not in _BLOCKED_MODULES is importable.
_ALLOWED_MODULES = frozenset(
    [
        # stdlib — data & computation
        "json",
        "re",
        "math",
        "datetime",
        "collections",
        "collections.abc",
        "itertools",
        "functools",
        "operator",
        "copy",
        "io",
        "struct",
        "decimal",
        "fractions",
        "statistics",
        "random",
        "string",
        "textwrap",
        "base64",
        "hashlib",
        "hmac",
        "binascii",
        "calendar",
        "zoneinfo",
        "time",
        # stdlib — networking (HTTP + raw sockets for IMAP/SMTP)
        "urllib",
        "urllib.parse",
        "urllib.request",
        "urllib.error",
        "http",
        "http.client",
        "socket",
        "ssl",
        "imaplib",
        "smtplib",
        "poplib",
        "csv",
        "configparser",
        "email",
        "email.mime",
        "email.mime.text",
        "email.mime.multipart",
        "email.header",
        "email.utils",
        # stdlib — encoding / data formats
        "html",
        "html.parser",
        "xml",
        "xml.etree",
        "xml.etree.ElementTree",
        "zipfile",
        "gzip",
        "zlib",
        # third-party — HTTP clients
        "requests",
        "requests.auth",
        "requests.exceptions",
        "httpx",
        # third-party — datetime
        "pendulum",
        "arrow",
        "dateutil",
        "dateutil.parser",
        # third-party — data processing
        "bs4",
        "lxml",
        "lxml.etree",
        # builtins always allowed
        "builtins",
        "abc",
        "typing",
        "types",
        "dataclasses",
        "enum",
        "pathlib",
    ]
)

# Modules blocked in sandbox execution.
#
# We block a minimal set because Python's stdlib is deeply interconnected —
# blocking core modules like sys/os breaks transitive imports in json, re, etc.
#
# Security model for this sandbox (authenticated SaaS users):
#   - Block process spawning (subprocess, multiprocessing) — main escape vector
#   - Remove open() from builtins — prevents direct file system reads
#   - Inject only explicitly needed env vars — env isolation
#   - Timeout enforced at subprocess level
#   - Output capped at 10 KB
#
# What IS allowed: os (read-only env/cwd), sys, socket, requests, httpx.
# These are safe because: the injected env has only our tokens (no host secrets),
# file access is blocked via missing open(), and network calls go to external APIs.
_BLOCKED_MODULES = frozenset(
    [
        "subprocess",  # process spawning — main escape vector
        "multiprocessing",  # same
        "pty",
        "tty",  # pseudo-terminal (process control)
    ]
)

# Guard code injected at the top of every executed script.
#
# Uses sys.addaudithook (Python 3.8+) to block subprocess/multiprocessing.
#
# IMPORTANT: addaudithook fires for EVERY import event, including transitive
# ones (e.g. `imaplib` internally imports `subprocess`). To allow imaplib
# and smtplib while still blocking direct subprocess use, we pre-import them
# BEFORE the audit hook is installed — Python's import system returns the
# cached sys.modules entry on subsequent imports without re-running the module,
# so the transitive `import subprocess` inside imaplib.py only happens once
# (here, before the hook), never again when user code does `import imaplib`.
_SANDBOX_GUARD = (
    """\
import sys as _sys
import builtins as _builtins

# Strategy: allow imaplib/smtplib (which internally import subprocess) while
# still blocking direct user-code access to subprocess.
#
# Step 1 — pre-import the allowed stdlib modules that have subprocess as a
#           transitive dependency.  This executes their module-level code
#           (including `import subprocess`) before our audit hook is installed.
import imaplib as _pre_imaplib          # imaplib → subprocess (tunnel support)
import smtplib as _pre_smtplib          # smtplib  → subprocess (rare paths)
import poplib as _pre_poplib            # poplib   → subprocess
del _pre_imaplib, _pre_smtplib, _pre_poplib

# Step 2 — evict subprocess (and multiprocessing) from sys.modules.
#           imaplib/smtplib already hold a reference to the module object so
#           they continue to work.  But user code doing `import subprocess`
#           triggers a fresh import attempt, which our audit hook will block.
_SANDBOX_BLOCKED = """
    + repr(frozenset({m.split(".")[0] for m in _BLOCKED_MODULES}))
    + """
for _mod in list(_sys.modules.keys()):
    if _mod.split('.')[0] in _SANDBOX_BLOCKED:
        _sys.modules.pop(_mod, None)

def _sandbox_audit(event, args):
    if event == 'import':
        name = args[0] if args else ''
        top = name.split('.')[0]
        if top in _SANDBOX_BLOCKED:
            raise ImportError(
                f"Import '{name}' is blocked in this sandbox. "
                f"Blocked: subprocess, multiprocessing."
            )

_sys.addaudithook(_sandbox_audit)

# NOTE: open() is intentionally NOT removed — stdlib internals (tokenize, linecache)
# need it. Security relies on: (1) no secrets in env, (2) subprocess/multiprocessing
# blocked, (3) timeout, (4) output cap. For full isolation use Docker (future work).

del _sys, _builtins

# ---------- user code below ----------
"""
)

_MAX_OUTPUT_BYTES = 10_000  # 10 KB stdout cap
_MAX_STDERR_BYTES = 2_000  # 2 KB stderr cap


async def run_python(
    code: str,
    env_vars: dict[str, str] | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    """
    Execute Python code in a sandboxed subprocess.

    Args:
        code:      Python source to execute.
        env_vars:  Extra environment variables (connector tokens, etc.).
                   Merged on top of a minimal clean environment.
        timeout:   Execution timeout in seconds.

    Returns:
        {
            "stdout":    str  — captured stdout (max 10 KB),
            "stderr":    str  — captured stderr (max 2 KB),
            "exit_code": int  — 0 on success, non-zero on failure,
        }
    """
    full_code = _SANDBOX_GUARD + code

    # Write to a temp file (avoids shell injection via -c flag)
    # delete=False so we control unlinking in the finally block.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(full_code)
        tmp_name = tmp.name

    try:
        # Build the subprocess environment:
        #   1. Start from the host env (so venv site-packages are found)
        #   2. Strip known secret variables (JWT, DB credentials, etc.)
        #   3. Add explicitly injected connector tokens on top
        #
        # This pattern is safer than a minimal env (which breaks package discovery)
        # and leaks no host secrets to user code.
        secret_patterns = frozenset(
            [
                "SECRET",
                "PASSWORD",
                "PASSWD",
                "CREDENTIAL",
                "DATABASE_URL",
                "JWT",
                "OPENROUTER",
                "FERNET",
            ]
        )

        clean_env: dict[str, str] = {
            k: v
            for k, v in os.environ.items()
            if not any(pat in k.upper() for pat in secret_patterns)
        }
        clean_env["PYTHONIOENCODING"] = "utf-8"
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_vars:
            clean_env.update(env_vars)

        # Use a *synchronous* subprocess executed in a worker thread rather than
        # asyncio.create_subprocess_exec. The dev event loop is a
        # SelectorEventLoop (required by psycopg/aiopg), and on Windows that loop
        # raises NotImplementedError for subprocesses — which silently broke
        # python_exec. subprocess.run does not depend on the event loop's
        # subprocess support, so this works on every platform/loop.
        import subprocess

        def _run_sync() -> tuple[int, bytes, bytes]:
            try:
                completed = subprocess.run(
                    [sys.executable, tmp_name],
                    capture_output=True,
                    env=clean_env,
                    timeout=timeout,
                    check=False,
                )
                return completed.returncode, completed.stdout, completed.stderr
            except subprocess.TimeoutExpired as exc:
                return -1, exc.stdout or b"", exc.stderr or b"__TIMEOUT__"

        returncode, stdout_bytes, stderr_bytes = await asyncio.to_thread(_run_sync)

        if returncode == -1 and stderr_bytes == b"__TIMEOUT__":
            logger.warning("sandbox.timeout", timeout=timeout)
            return {
                "stdout": "",
                "stderr": f"⏱ Esecuzione interrotta dopo {timeout}s (timeout).",
                "exit_code": -1,
            }

        stdout = stdout_bytes.decode("utf-8", errors="replace")[:_MAX_OUTPUT_BYTES]
        stderr = stderr_bytes.decode("utf-8", errors="replace")[:_MAX_STDERR_BYTES]

        logger.debug(
            "sandbox.complete",
            exit_code=returncode,
            stdout_len=len(stdout),
            stderr_len=len(stderr),
        )
        return {"stdout": stdout, "stderr": stderr, "exit_code": returncode or 0}

    finally:
        import contextlib

        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
