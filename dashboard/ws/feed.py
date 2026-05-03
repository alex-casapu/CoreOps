import sys
from pathlib import Path

# Aggiunge CoreOps/ al path così "shared" è importabile anche dalla dashboard
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from shared.events import manager  # noqa: E402

from fastapi import WebSocket, WebSocketDisconnect  # noqa: E402


async def ws_feed(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
