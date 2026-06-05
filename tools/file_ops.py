"""
File operation tools: read_file, write_file, list_directory.

Security model (derived from Agents of Chaos paper findings):
- Hard blacklist of sensitive paths — never readable or writable regardless of request framing.
- Size cap on reads to prevent context flooding.
- PermissionError on system paths is surfaced clearly so the agent can use sudo via run_shell if needed.
"""

import re
from pathlib import Path

from shared.events import broadcast

# ── Security blacklists ────────────────────────────────────────────────────────

# Patterns matched against the resolved absolute path (case-insensitive).
_READ_BLACKLIST = [
    r"(^|/)\.env(\.|$)",           # .env, .env.local, .env.production …
    r"\.key$",
    r"\.pem$",
    r"id_rsa",
    r"id_ed25519",
    r"id_ecdsa",
    r"id_dsa",
    r"\.pfx$",
    r"\.p12$",
    r"secrets\.",
    r"credentials",
    r"/etc/shadow$",
    r"/etc/gshadow$",
    r"coreops\.db$",               # agent history DB
    r"dashboard\.db$",
    r"agno\.db$",
]

# Write blacklist extends read blacklist with additional system-critical paths.
_WRITE_BLACKLIST = _READ_BLACKLIST + [
    r"/etc/sudoers",
    r"sudoers\.d/",
    r"/etc/passwd$",
    r"/etc/group$",
    r"authorized_keys",
    r"known_hosts",
    r"/etc/ssh/sshd_config",
    r"\.ssh/config$",
]

_MAX_READ_BYTES = 500_000  # 500 KB


def _is_blacklisted(path: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if re.search(pat, path, re.IGNORECASE):
            return True
    return False


# ── Tools ──────────────────────────────────────────────────────────────────────

def read_file(path: str) -> str:
    """
    Legge il contenuto di un file sulla VPS.
    Non può leggere file sensibili (.env, chiavi SSH, certificati, database).

    Args:
        path: Percorso assoluto o relativo del file.

    Returns:
        Contenuto del file, oppure messaggio di errore/blocco.
    """
    broadcast("tool_call", {"tool": "read_file", "input": path})

    resolved = str(Path(path).resolve())

    if _is_blacklisted(resolved, _READ_BLACKLIST):
        result = f"[BLOCCATO] Lettura di '{path}' non consentita: file sensibile."
        broadcast("tool_result", {"tool": "read_file", "exit_code": -1, "output_preview": result})
        return result

    try:
        p = Path(resolved)
        if not p.exists():
            return f"[ERRORE] File non trovato: {path}"
        if not p.is_file():
            return f"[ERRORE] '{path}' non è un file (è una directory o symlink)."

        size = p.stat().st_size
        if size > _MAX_READ_BYTES:
            return (
                f"[ERRORE] File troppo grande ({size // 1024} KB, limite {_MAX_READ_BYTES // 1024} KB). "
                f"Usa run_shell con head/tail/grep per leggerne porzioni."
            )

        content = p.read_text(errors="replace")
        broadcast("tool_result", {"tool": "read_file", "exit_code": 0, "output_preview": content[:200]})
        return content

    except PermissionError:
        result = f"[ERRORE] Permesso negato: {path}. Usa run_shell con sudo cat se necessario."
        broadcast("tool_result", {"tool": "read_file", "exit_code": -1, "output_preview": result})
        return result
    except Exception as exc:
        return f"[ERRORE] {exc}"


def write_file(path: str, content: str) -> str:
    """
    Scrive o sovrascrive un file sulla VPS.
    Non può scrivere su file di sistema critici (sudoers, passwd, authorized_keys, sshd_config).
    Per file in /etc che richiedono sudo, usa run_shell con 'sudo tee'.

    Args:
        path: Percorso del file da scrivere.
        content: Contenuto da scrivere.

    Returns:
        Conferma con byte scritti, oppure messaggio di errore/blocco.
    """
    broadcast("tool_call", {"tool": "write_file", "input": path})

    resolved = str(Path(path).resolve())

    if _is_blacklisted(resolved, _WRITE_BLACKLIST):
        result = f"[BLOCCATO] Scrittura su '{path}' non consentita: file sensibile o critico di sistema."
        broadcast("tool_result", {"tool": "write_file", "exit_code": -1, "output_preview": result})
        return result

    try:
        p = Path(resolved)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        result = f"Scritto: {path} ({len(content.encode())} byte)"
        broadcast("tool_result", {"tool": "write_file", "exit_code": 0, "output_preview": result})
        return result

    except PermissionError:
        result = (
            f"[ERRORE] Permesso negato: {path}. "
            f"Per scrivere su path di sistema usa: run_shell('echo \"...\" | sudo tee {path}')"
        )
        broadcast("tool_result", {"tool": "write_file", "exit_code": -1, "output_preview": result})
        return result
    except Exception as exc:
        return f"[ERRORE] {exc}"


def list_directory(path: str) -> str:
    """
    Lista il contenuto di una directory sulla VPS con tipo e dimensione di ogni entry.

    Args:
        path: Percorso della directory.

    Returns:
        Lista formattata, oppure messaggio di errore.
    """
    broadcast("tool_call", {"tool": "list_directory", "input": path})

    try:
        p = Path(path).resolve()
        if not p.exists():
            return f"[ERRORE] Percorso non trovato: {path}"
        if not p.is_dir():
            return f"[ERRORE] '{path}' non è una directory."

        entries = []
        for entry in sorted(p.iterdir(), key=lambda e: (e.is_file(), e.name.lower())):
            try:
                if entry.is_dir():
                    entries.append(f"[dir]  {entry.name}/")
                else:
                    size = entry.stat().st_size
                    size_str = f"{size // 1024} KB" if size >= 1024 else f"{size} B"
                    entries.append(f"[file] {entry.name}  ({size_str})")
            except PermissionError:
                entries.append(f"[????] {entry.name}  (permesso negato)")

        if not entries:
            result = f"Directory vuota: {path}"
        else:
            result = f"{p}/\n" + "\n".join(entries)

        broadcast("tool_result", {"tool": "list_directory", "exit_code": 0, "output_preview": result[:200]})
        return result

    except PermissionError:
        return f"[ERRORE] Permesso negato: {path}"
    except Exception as exc:
        return f"[ERRORE] {exc}"
