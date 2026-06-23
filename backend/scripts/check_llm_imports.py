#!/usr/bin/env python3
"""
CI lint rule: no LLM SDK imports outside privacy_router/.

Enforces Invariante 5 (ADR-007): the Privacy Router is the sole authorised
caller of external LLMs.  Any file outside backend/src/caro/privacy_router/
that imports anthropic, openai, or contacts known LLM endpoints via httpx
will cause this script to exit 1 and block CI.

Usage:
    uv run python scripts/check_llm_imports.py
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

# Root of the Python source tree, relative to the repo's backend/ directory
_SRC_ROOT = Path(__file__).parent.parent / "src" / "caro"

# Directory that IS allowed to import LLM SDKs
_ALLOWED_DIR = _SRC_ROOT / "privacy_router"

# Forbidden top-level module names (import X or from X ...)
_FORBIDDEN_MODULES = {"anthropic", "openai"}

# Strings that indicate an httpx call to a forbidden LLM endpoint
_FORBIDDEN_URL_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"openrouter\.ai"),
    re.compile(r"anthropic\.com"),
    re.compile(r"openai\.com"),
]


def _is_allowed(path: Path) -> bool:
    """Return True if *path* is inside the privacy_router package."""
    try:
        path.relative_to(_ALLOWED_DIR)
        return True
    except ValueError:
        return False


def _check_imports(tree: ast.AST) -> list[str]:
    """Return list of violation descriptions found in an AST."""
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in _FORBIDDEN_MODULES:
                    violations.append(f"line {node.lineno}: forbidden `import {alias.name}`")
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".")[0]
            if top in _FORBIDDEN_MODULES:
                violations.append(f"line {node.lineno}: forbidden `from {node.module} import ...`")
    return violations


def _check_url_strings(source: str, path: Path) -> list[str]:
    """Scan raw source for httpx calls that reference forbidden LLM URLs."""
    violations: list[str] = []
    # Only flag files that actually use httpx
    if "httpx" not in source:
        return violations
    for lineno, line in enumerate(source.splitlines(), start=1):
        for pattern in _FORBIDDEN_URL_PATTERNS:
            if pattern.search(line):
                violations.append(
                    f"line {lineno}: httpx call to forbidden LLM endpoint "
                    f"({pattern.pattern!r} in: {line.strip()!r})"
                )
    return violations


def main() -> int:
    failures: list[tuple[Path, list[str]]] = []

    for py_file in sorted(_SRC_ROOT.rglob("*.py")):
        if _is_allowed(py_file):
            continue  # privacy_router/ may do whatever it likes

        source = py_file.read_text(encoding="utf-8")

        try:
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            # Don't block CI on syntax errors — ruff/mypy will catch them
            print(f"[WARN] Could not parse {py_file}: {exc}", file=sys.stderr)
            continue

        violations = _check_imports(tree) + _check_url_strings(source, py_file)
        if violations:
            failures.append((py_file, violations))

    if failures:
        print("❌  LLM import violations detected:\n", file=sys.stderr)
        for path, viols in failures:
            rel = path.relative_to(_SRC_ROOT.parent.parent)
            print(f"  {rel}", file=sys.stderr)
            for v in viols:
                print(f"    • {v}", file=sys.stderr)
        print(
            "\nOnly backend/src/caro/privacy_router/ may import LLM SDKs "
            "or contact LLM endpoints directly.",
            file=sys.stderr,
        )
        return 1

    print(
        f"✅  No LLM import violations in {_SRC_ROOT.relative_to(Path.cwd())} "
        f"(excluding privacy_router/)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
