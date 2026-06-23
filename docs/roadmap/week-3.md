# Settimana 3 — Privacy Router + Primo Orchestrator LangGraph

**Obiettivo**: L'assistente risponde davvero, non più echo. Streaming end-to-end token per token.

**Invarianti principali**: 5 (Privacy Router unico punto LLM)

**ADR di riferimento**: ADR-003 (LangGraph + wrapper), ADR-007 (Privacy Router), Rischio R4 (latenza), R5 (costi)

---

## Acceptance criteria

- [ ] Risposta in streaming SSE/WS token per token visibile in UI
- [ ] Privacy Router è l'UNICO punto LLM: CI lint check blocca import non autorizzati
- [ ] Ogni chiamata LLM loggata su `LLMCallLog` con model, tokens, latency
- [ ] `MOCK_LLM=true` fa girare tutto senza chiamate reali (usato in CI)
- [ ] Conversazione semplice funziona con contesto degli ultimi N messaggi

---

## Task dettagliati

### 3.1 — Account OpenRouter e Settings

Verifica con Alex che ha account OpenRouter con crediti. Aggiunge `OPENROUTER_API_KEY` a `.env`.
In `backend/src/caro/config.py`: già presente `openrouter_api_key` e `mock_llm`.

### 3.2 — Privacy Router

**File**: `backend/src/caro/privacy_router/client.py`

```python
class ModelTier(str, Enum):
    ECONOMY = "economy"   # → anthropic/claude-haiku-4-5 via OpenRouter
    PREMIUM = "premium"   # → anthropic/claude-sonnet-4-5 via OpenRouter

@dataclass
class LLMResponse:
    content: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: float

class PrivacyRouter:
    async def chat(
        self,
        messages: list[dict],
        tier: ModelTier = ModelTier.ECONOMY,
        stream: bool = True,
        tenant_id: str | None = None,
    ) -> AsyncIterator[str] | LLMResponse
```

Implementazione:
- Se `MOCK_LLM=true`: restituisce risposta mock senza chiamate HTTP
- Altrimenti: chiama OpenRouter via httpx async, gestisce streaming
- Sempre logga su `LLMCallLog` (asincrono, non blocca)

### 3.3 — Schema LLMCallLog + tabella

**File**: `backend/src/caro/privacy_router/models.py`

```python
class LLMCallLog(Base):
    id: uuid (PK)
    tenant_id: uuid nullable
    model: str
    tier: str
    tokens_in: int
    tokens_out: int
    cost_usd_estimate: Decimal(10,6)
    latency_ms: int
    called_at: datetime
    # Aggregato/anonimizzato dopo 90 giorni (ADR-002)
```

Migration: `make db-migrate-create m="llm_call_log"`.

### 3.4 — CI lint rule: no LLM import fuori da privacy_router

**File**: `backend/scripts/check_llm_imports.py`

Script Python che scansiona `backend/src/caro/` ricorsivamente e fallisce se trova:
- `import anthropic`, `import openai`, `from anthropic`, `from openai`
- `httpx` usato con URL che contiene `openrouter.ai` o `anthropic.com` o `openai.com`

Eccettuato: qualsiasi file dentro `privacy_router/`.

Aggiungi step in CI `backend` job: `uv run python scripts/check_llm_imports.py`.

### 3.5 — Orchestrator base

**File**: `backend/src/caro/orchestrator/graph.py`

LangGraph supervisor state machine:

```python
class OrchestratorState(TypedDict):
    messages: list[dict]
    intent: str | None
    context: dict
    response_stream: AsyncIterator[str] | None

# Nodi
async def classify_intent(state) -> OrchestratorState
async def generate_response(state) -> OrchestratorState

# Graph
workflow = StateGraph(OrchestratorState)
workflow.add_node("classify_intent", classify_intent)
workflow.add_node("generate_response", generate_response)
workflow.add_edge("classify_intent", "generate_response")
workflow.set_entry_point("classify_intent")
```

**File**: `backend/src/caro/orchestrator/runtime.py` — wrapper pubblico:

```python
async def run_orchestrator(
    conversation_id: str,
    user_message: str,
    recent_messages: list[dict],
) -> AsyncIterator[str]
```

### 3.6 — WebSocket streaming

Aggiorna `backend/src/caro/channel_gateway/router.py`:
- Invece di echo, chiama `run_orchestrator()`
- Fa streaming dei token via WebSocket: ogni token è un messaggio WS `{type: "token", content: "..."}`
- Al termine: `{type: "message_complete", message_id: "..."}`

### 3.7 — Frontend streaming UI

Aggiorna hook `useWebSocket` / `useChat`:
- Gestisce messaggi `{type: "token"}` appendendo al messaggio assistant in corso
- Gestisce `{type: "message_complete"}` per finalizzare il messaggio
- UI mostra cursore animato durante streaming

### 3.8 — Eval set base

**File**: `backend/tests/evals/conversations.yaml`

10 coppie input/output minimali. CI job non-bloccante (`continue-on-error: true`) che misura se le risposte sono "ragionevoli" (lunghezza, non vuote, non errori).

---

## Note di implementazione

- OpenRouter base URL: `https://openrouter.ai/api/v1`
- Header richiesti: `Authorization: Bearer {key}`, `HTTP-Referer: https://caro.app`, `X-Title: Caro`
- Cost estimate: per Claude Haiku ~$0.00025/1K input token, ~$0.00125/1K output token. Calcola in modo approssimativo.
- Il wrapper LangGraph in `runtime.py` è critico: isola completamente l'import di `langgraph`. Se LangGraph cambia API, si modifica solo `runtime.py`.
- Checkpointing LangGraph: per ora non serve — lo aggiungiamo nella week-4 quando abbiamo il Memory Service.
