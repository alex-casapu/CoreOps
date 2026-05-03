"""
Singleton ConnectionManager condiviso tra agent.py e dashboard/ws/feed.py.
Quando i due moduli girano nello stesso processo, condividono la stessa istanza
e i broadcast dell'agente raggiungono i client WebSocket della dashboard.
Se i processi sono separati, manager._active è sempre vuota: broadcast è un no-op.
"""
import asyncio
from datetime import datetime, timezone
from typing import Any


class ConnectionManager:
    def __init__(self) -> None:
        self._active: list[Any] = []  # WebSocket instances (no FastAPI import needed)

    async def connect(self, ws: Any) -> None:
        await ws.accept()
        self._active.append(ws)

    def disconnect(self, ws: Any) -> None:
        if ws in self._active:
            self._active.remove(ws)

    async def broadcast(self, data: dict) -> None:
        if not self._active:
            return
        dead = []
        for ws in list(self._active):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _do_broadcast(event_type: str, data: dict) -> None:
    await manager.broadcast({"type": event_type, "timestamp": _now(), "data": data})


def broadcast(event_type: str, data: dict) -> None:
    """
    Fire-and-forget broadcast. Sicuro da chiamare in codice sync o async.
    Se non c'è event loop attivo (es. durante test), è un no-op silenzioso.
    """
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_do_broadcast(event_type, data))
    except RuntimeError:
        pass
