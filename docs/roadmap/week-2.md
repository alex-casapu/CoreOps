# Settimana 2 — Conversation Service + Channel Gateway + Chat UI

**Obiettivo**: Utente può conversare con un assistente che fa solo echo, ma la conversazione persiste e funziona cross-tab (cross-device).

**Invarianti principali**: 1 (identità singola, cross-canale)

**ADR di riferimento**: ADR-005 (monolite modulare), componenti 1+3 (Architecture doc sezione 2)

---

## Acceptance criteria

- [ ] Utente apre `/chat`, scrive, vede messaggio salvato, riceve risposta echo
- [ ] Apre `/chat` su altro browser tab con stesso account → vede stessa conversazione
- [ ] WebSocket gestisce riconnessione automatica (test di disconnessione artificiale)
- [ ] Endpoint REST conversation funzionanti e testati
- [ ] Test Playwright cross-tab: messaggio da tab A appare in tab B entro 2s

---

## Task dettagliati

### 2.1 — Schema Conversation + Message

**File**: `backend/src/caro/conversation/models.py`

```python
class Conversation(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    user_id: uuid FK→User
    title: str(255) nullable (auto-generato dal primo messaggio)
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime nullable

class Message(Base):
    id: uuid (PK)
    conversation_id: uuid FK→Conversation
    role: Enum("user", "assistant", "system")
    content: text
    content_type: Enum("text", "markdown", "json") default "text"
    metadata: jsonb nullable (es. provenance, tool_calls)
    created_at: datetime  # append-only, no updated_at
```

Migration Alembic: `make db-migrate-create m="conversation_schema"`.
Indici: `(conversation_id, created_at DESC)` su Message.
RLS su entrambe le tabelle (come week-1).

### 2.2 — Conversation Service

**File**: `backend/src/caro/conversation/service.py`

```python
class ConversationService:
    async def create_conversation(self, user_id, tenant_id) -> Conversation
    async def get_conversation(self, conversation_id, user_id) -> Conversation | None
    async def list_conversations(self, user_id, limit=20) -> list[Conversation]
    async def append_message(self, conversation_id, role, content, metadata=None) -> Message
    async def get_recent_messages(self, conversation_id, limit=20) -> list[Message]
```

### 2.3 — REST endpoints conversation

**File**: `backend/src/caro/conversation/router.py`

Endpoints (tutti richiedono JWT):
- `POST /api/conversations` → crea nuova conversation
- `GET /api/conversations` → lista conversations utente
- `GET /api/conversations/{id}` → singola conversation
- `GET /api/conversations/{id}/messages` → messaggi recenti (query param: limit, before_id)

Schema Pydantic di response: `ConversationOut`, `MessageOut`.

### 2.4 — Channel Gateway WebSocket

**File**: `backend/src/caro/channel_gateway/router.py`

WebSocket endpoint: `GET /api/ws/chat/{conversation_id}`

Flow:
1. Handshake: auth JWT via query param `token=...` (WebSocket non ha header standard)
2. Set tenant context in DB session
3. Riceve messaggi JSON: `{type: "message", content: "..."}`
4. Persiste via ConversationService
5. Risponde con echo: `{type: "message", role: "assistant", content: "ho ricevuto: {content}", conversation_id: "..."}`
6. Gestisce disconnessione gracefully

### 2.5 — Frontend Chat UI

**File**: `frontend/app/chat/page.tsx` e `frontend/app/chat/[id]/page.tsx`

Componenti:
- `ConversationSidebar` — lista conversazioni, click per aprire, bottone "nuova conversazione"
- `MessageList` — lista messaggi con scroll-to-bottom automatico
- `MessageInput` — textarea con invio su Enter (Shift+Enter per newline)
- Hook `useWebSocket(conversationId)` — gestisce connessione WS, reconnect exponential backoff, stato `{messages, status, send}`

Layout: sidebar a sinistra (240px), area messaggi a destra, input in basso. Responsive mobile.

### 2.6 — Test cross-tab Playwright

**File**: `frontend/tests/e2e/cross-tab.spec.ts`

Setup: due browser context con stesso cookie di sessione (stesso user).
Test: context A invia messaggio → attende risposta → context B verifica che il messaggio è visibile.

Aggiungere Playwright come dev dependency, script `npm run test:e2e`.

### 2.7 — Test unitari Conversation Service

**File**: `backend/tests/test_conversation.py`

Testa: create, append_message, get_recent_messages con mock di DB session.
Testa invariante 1: due utenti diversi non possono vedere conversazioni altrui (RLS context).

---

## Note di implementazione

- Per il WebSocket auth senza header HTTP standard: JWT nel query param è accettabile per MVP. In v2 si può usare il protocollo WS Sec-WebSocket-Protocol per passare il token più elegantemente.
- Il titolo della conversazione può essere auto-generato sul primo messaggio utente (take first 60 chars). Non richiedere LLM per questo nel week-2.
- Playwright richiede browser headless installati: `npx playwright install` (aggiungere al Makefile `make install-test-browsers`).
- Streaming della risposta: la UI deve essere già pronta a ricevere token stream, anche se ora arriva solo echo in un colpo solo. Usare la stessa struttura di messaggio che useremo per lo streaming LLM.
