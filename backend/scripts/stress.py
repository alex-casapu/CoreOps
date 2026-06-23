"""Stress / load harness for the Caro orchestrator (dev).

Modes:
  multistep   — run complex multi-tool prompts, report latency + steps + events
  concurrency — fire N parallel chats, report latency distribution + error rate

Auth: reuses a Better Auth session token. Creates throwaway conversations.
NOTE: embeddings are mocked in dev (zero vector) so RAG *relevance* is not
measured here — only plumbing/latency. Nothing is approved → nothing is sent.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time

import httpx
import websockets

TOK = "RB3pcJRKfTHQn1Wy1rsvEgOXJUjyTsMd"
HTTP = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000/api/ws/chat"


async def new_conversation() -> str:
    async with httpx.AsyncClient() as c:
        r = await c.post(f"{HTTP}/api/conversations", headers={"Authorization": f"Bearer {TOK}"}, json={})
        return r.json()["id"]


async def run_turn(conv: str, prompt: str, timeout: float = 180.0) -> dict:
    """One chat turn. Returns timing + observed events."""
    url = f"{WS}/{conv}?token={TOK}"
    t0 = time.perf_counter()
    first_token_at = None
    reply, events, done = "", [], False
    try:
        async with websockets.connect(url, max_size=None, open_timeout=20) as ws:
            await ws.send(json.dumps({"type": "message", "content": prompt}))
            while True:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=(5 if done else timeout)))
                except asyncio.TimeoutError:
                    break
                t = msg.get("type")
                if t == "token":
                    if first_token_at is None:
                        first_token_at = time.perf_counter()
                    reply += msg.get("content", "")
                else:
                    events.append(t)
                    if t in ("message_complete", "error"):
                        done = True
        ok = done
        err = None
    except Exception as e:
        ok = False
        err = f"{type(e).__name__}: {e}"
    dt = time.perf_counter() - t0
    return {
        "ok": ok, "err": err, "wall_ms": round(dt * 1000),
        "ttft_ms": round((first_token_at - t0) * 1000) if first_token_at else None,
        "reply_len": len(reply), "events": events, "reply": reply[:120],
    }


# ── Scenarios ─────────────────────────────────────────────────────────────────

MULTISTEP = [
    ("2-tool",    "Quante email non lette ho e quanti eventi ho nei prossimi 7 giorni? Dammi i due numeri."),
    ("python",    "Usa python per calcolare la somma dei primi 50 numeri primi e dimmi solo il risultato."),
    ("read+web",  "Leggi le mie email importanti, poi cerca sul web chi e il mittente della prima e riassumi in 2 righe."),
    ("chain",     "Leggi le ultime 5 email, raggruppale per mittente, e per il gruppo piu numeroso proponi una bozza di risposta."),
    ("websearch", "Cerca sul web le ultime 3 notizie su OpenAI e fammi un riassunto puntato con le fonti."),
]


async def mode_multistep():
    print("=== MULTI-STEP TASKS (real LLM, sequential) ===\n")
    for label, prompt in MULTISTEP:
        conv = await new_conversation()
        r = await run_turn(conv, prompt)
        print(f"[{label:10}] {r['wall_ms']:>6}ms  ttft={r['ttft_ms']}  len={r['reply_len']:>4}  "
              f"events={r['events']}  ok={r['ok']}{'  ERR='+r['err'] if r['err'] else ''}")
        print(f"             reply: {r['reply']!r}")


async def mode_concurrency(n: int = 8):
    print(f"=== CONCURRENCY: {n} parallel chats (real LLM) ===\n")
    convs = await asyncio.gather(*[new_conversation() for _ in range(n)])
    prompt = "Rispondi in una frase: qual e la capitale d'Italia?"
    t0 = time.perf_counter()
    results = await asyncio.gather(*[run_turn(c, prompt) for c in convs])
    total = time.perf_counter() - t0
    oks = [r for r in results if r["ok"]]
    lat = sorted(r["wall_ms"] for r in oks)
    print(f"completed {len(oks)}/{n} ok in {total:.1f}s wall")
    if lat:
        print(f"latency ms: min={lat[0]} p50={statistics.median(lat):.0f} "
              f"p95={lat[int(len(lat)*0.95)-1]} max={lat[-1]}")
    for r in results:
        if not r["ok"]:
            print("  FAIL:", r["err"])


async def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "multistep"
    if mode == "multistep":
        await mode_multistep()
    elif mode == "concurrency":
        await mode_concurrency(int(sys.argv[2]) if len(sys.argv) > 2 else 8)


if __name__ == "__main__":
    asyncio.run(main())
