import json
import os
import sqlite3
import subprocess
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter()

_AGNO_DB   = Path(__file__).parent.parent.parent / "agno.db"    # legacy
_HISTORY_DB = Path(__file__).parent.parent.parent / "coreops.db"

# Session shared with Telegram — same history, two interfaces.
_SESSION_ID = os.getenv("TELEGRAM_OWNER_ID", "dashboard")


# ── Status ────────────────────────────────────────────────────────────────────

@router.get("/status")
async def agent_status():
    pid = subprocess.run(
        "pgrep -f 'run.py'", shell=True, capture_output=True, text=True
    ).stdout.strip()
    return {"running": bool(pid), "pid": pid or None}


# ── History ───────────────────────────────────────────────────────────────────

@router.get("/history")
async def conversation_history(session_id: str = _SESSION_ID, limit: int = 50):
    """
    Reads from coreops.db (new clean table).
    Falls back to agno.db for old sessions.
    """
    if _HISTORY_DB.exists():
        try:
            conn = sqlite3.connect(str(_HISTORY_DB))
            cur = conn.execute(
                "SELECT role, content FROM messages "
                "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            )
            rows = cur.fetchall()
            conn.close()
            messages = [{"role": r, "content": c} for r, c in reversed(rows)]
            if messages:
                return {"messages": messages, "source": "coreops.db"}
        except Exception as exc:
            return {"messages": [], "error": str(exc)}

    # Legacy fallback — agno.db
    if _AGNO_DB.exists():
        try:
            conn = sqlite3.connect(str(_AGNO_DB))
            cur = conn.execute(
                "SELECT memory FROM agent_sessions WHERE session_id = ? "
                "ORDER BY updated_at DESC LIMIT 1",
                (session_id,),
            )
            row = cur.fetchone()
            conn.close()
            if row and row[0]:
                data  = json.loads(row[0])
                runs  = data.get("runs", [])
                msgs  = []
                for run in runs[-limit:]:
                    if m := run.get("message"):
                        msgs.append({"role": "user", "content": m.get("content", "")})
                    if r := run.get("response"):
                        msgs.append({"role": "assistant", "content": r.get("content", "")})
                return {"messages": msgs[-limit:], "source": "agno.db (legacy)"}
        except Exception as exc:
            return {"messages": [], "error": str(exc)}

    return {"messages": []}


# ── Chat ──────────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: str = _SESSION_ID


@router.post("/chat")
async def chat(payload: ChatRequest, req: Request):
    """
    Send a message to the agent and get a response.
    Uses the same session_id as Telegram so history is shared.
    """
    try:
        # Lazy import — agent.py is in the project root, added to sys.path by run.py
        from agent import process_message  # noqa: PLC0415

        user_id = int(payload.session_id) if payload.session_id.isdigit() else 0
        response = await process_message(user_id, payload.message)
        return {"response": response, "ok": True}

    except Exception as exc:
        import logging
        logging.getLogger(__name__).error("Chat error: %s", exc, exc_info=True)
        return {"response": f"[ERRORE] {exc}", "ok": False}
