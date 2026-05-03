import json
import sqlite3
import subprocess
from pathlib import Path

from fastapi import APIRouter

router = APIRouter()

_AGNO_DB = Path(__file__).parent.parent.parent / "agno.db"


def _raw(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
    return (r.stdout + r.stderr).strip()


@router.get("/status")
async def agent_status():
    pid = _raw("pgrep -f 'bot.py'")
    running = bool(pid)
    return {"running": running, "pid": pid or None}


@router.get("/history")
async def conversation_history(session_id: str = "972282629", limit: int = 50):
    if not _AGNO_DB.exists():
        return {"messages": []}

    try:
        conn = sqlite3.connect(str(_AGNO_DB))
        cur = conn.cursor()
        cur.execute(
            "SELECT memory FROM agent_sessions WHERE session_id = ? ORDER BY updated_at DESC LIMIT 1",
            (session_id,),
        )
        row = cur.fetchone()
        conn.close()
    except Exception as e:
        return {"messages": [], "error": str(e)}

    if not row or not row[0]:
        return {"messages": []}

    data = json.loads(row[0])
    runs = data.get("runs", [])

    messages = []
    for run in runs[-limit:]:
        if msg := run.get("message"):
            messages.append({"role": "user", "content": msg.get("content", "")})
        if resp := run.get("response"):
            messages.append({"role": "assistant", "content": resp.get("content", "")})

    return {"messages": messages[-limit:]}
