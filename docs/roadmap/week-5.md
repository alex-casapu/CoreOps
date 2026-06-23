# Settimana 5 — Tool Runner + Action Approval Gate + MCP Gmail

**Obiettivo**: L'assistente può leggere Gmail e proporre bozze di risposta che l'utente approva esplicitamente.

**Invarianti principali**: 2 (nessuna azione esterna senza approvazione)

**ADR di riferimento**: ADR-004 (MCP), ADR-008 (Action Gate first-class), Scenario B+C (docs/02-architecture.md sezione 3), Rischio R2 (approval gate fastidioso)

---

## Acceptance criteria

- [ ] `"leggi le mail di oggi"` funziona e mostra lista inbox Gmail
- [ ] `"rispondi a X che ok per martedì"` → bozza in pending_action → utente approva → mail inviata
- [ ] Tool write-external MAI eseguito senza approvazione (test unitario che lo verifica)
- [ ] UI inbox-actions con bulk approve
- [ ] ActionAuditLog immutabile su ogni evento
- [ ] CI: test invariante 2 passa

---

## Task dettagliati

### 5.1 — Schema Skills & Actions

**File**: `backend/src/caro/action_gate/models.py`

```python
class PendingAction(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    user_id: uuid FK→User
    conversation_id: uuid FK→Conversation nullable
    action_type: str(100)  # es. "gmail.send_reply", "gcal.create_event"
    payload: jsonb  # parametri dell'azione
    assumptions: jsonb  # assunzioni fatte per costruire questa azione
    provenance: jsonb  # source_refs che hanno portato all'azione
    risk_level: Enum("read_only", "write_internal", "write_external")
    status: Enum("pending", "approved", "rejected", "executed", "failed")
    created_at: datetime
    updated_at: datetime

class ActionAuditLog(Base):
    id: uuid (PK, immutabile — NO soft delete, NO update)
    pending_action_id: uuid FK→PendingAction
    tenant_id: uuid FK→Tenant
    user_id: uuid FK→User
    event_type: Enum("created", "approved", "rejected", "executed", "failed")
    event_data: jsonb
    occurred_at: datetime server_default now()
    # Nessun updated_at, nessun deleted_at — immutabile
```

Migration Alembic + RLS.

### 5.2 — Tool Runner

**File**: `backend/src/caro/tool_runner/runner.py`

```python
class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    WRITE_INTERNAL = "write_internal"
    WRITE_EXTERNAL = "write_external"

@dataclass
class Tool:
    name: str
    risk_level: RiskLevel
    handler: Callable

class ToolRunner:
    def register(self, tool: Tool) -> None
    async def execute(self, tool_name: str, params: dict, user_context: UserContext) -> Any:
        """
        Se risk_level == READ_ONLY: esegue direttamente
        Se risk_level == WRITE_INTERNAL: esegue con audit log
        Se risk_level == WRITE_EXTERNAL: crea PendingAction, NON esegue
        """
```

Default-deny: tool non registrato → raise `ToolNotFoundError`.

### 5.3 — Action Approval Gate Service + endpoints

**File**: `backend/src/caro/action_gate/service.py` e `router.py`

Endpoints:
- `GET /api/actions/pending` — lista pending actions dell'utente
- `POST /api/actions/{id}/approve` — approva (esegue l'azione, logga su AuditLog)
- `POST /api/actions/{id}/reject` — rifiuta (logga su AuditLog, segnale negativo a Memory)
- `POST /api/actions/{id}/edit-and-approve` — modifica payload + approva

### 5.4 — MCP Gmail server

**Directory**: `backend/mcp_servers/gmail/`

```
gmail/
├── pyproject.toml        (package standalone)
├── server.py             (MCP server entry point)
├── tools/
│   ├── list_inbox.py     (READ_ONLY)
│   ├── get_thread.py     (READ_ONLY)
│   ├── compose_draft.py  (WRITE_INTERNAL)
│   └── send_email.py     (WRITE_EXTERNAL)
└── oauth.py              (Google OAuth flow)
```

MCP server comunica con il backend via stdio (subprocess). Ogni tool è registrato nel ToolRunner del backend con il risk_level appropriato.

OAuth Gmail: redirect URI `/api/connectors/gmail/callback`. Token cifrato con chiave derivata da `JWT_SECRET` prima di salvare in `Connector.oauth_token_encrypted`.

### 5.5 — Skill email triage

**File**: `backend/src/caro/skills/email_triage.py`

```python
async def email_triage_skill(user_context, date_range="today") -> list[EmailSummary]:
    """
    1. ToolRunner.execute("gmail.list_inbox", {date_range})  # READ_ONLY
    2. Pre-filtering deterministico (rimuove newsletter/promo)
    3. Privacy Router ECONOMY per categorizzare + riassumere batch
    4. Restituisce lista strutturata {from, subject, summary, priority}
    """
```

### 5.6 — Skill email compose reply

**File**: `backend/src/caro/skills/email_compose.py`

```python
async def email_compose_skill(user_context, thread_id, instruction) -> PendingAction:
    """
    1. ToolRunner.execute("gmail.get_thread", {thread_id})  # READ_ONLY
    2. Memory.lookup_entity per la persona del thread
    3. Memory.get_user_profile per stile di scrittura
    4. Privacy Router PREMIUM per generare bozza
    5. ToolRunner.execute("gmail.send_email", {draft})  # WRITE_EXTERNAL → crea PendingAction
    """
```

### 5.7 — UI Inbox Actions

**File**: `frontend/app/inbox-actions/page.tsx`

Layout:
- Filtri per tipo (mail, calendar — anticipiamo week-6)
- Cards con: tipo azione, destinatario, subject, bozza, assumptions, provenance
- Pulsanti: Approva, Modifica, Rifiuta
- Bulk approve (checkbox + "approva selezionate")

### 5.8 — Card approvazione inline in chat

Quando la conversazione genera una PendingAction, nel WebSocket message:
`{type: "pending_action", action_id: "...", preview: {...}}`

Frontend mostra card inline nel chat con bottoni Approva / Modifica / Rifiuta.

### 5.9 — Test invariante 2

**File**: `backend/tests/test_action_gate.py`

```python
async def test_write_external_never_executes_without_approval():
    # Chiedi all'Orchestrator di fare un'azione write_external
    # Verifica che NON sia stata eseguita
    # Verifica che sia in PendingAction con status=pending
    # Verifica che ActionAuditLog abbia event_type=created
    assert action.status == "pending"
    assert audit_log.event_type == "created"
    # La mail NON è stata inviata
```

---

## Note di implementazione

- Il MCP server Gmail gira come subprocess isolato. In Docker: `mcp_gmail` come servizio nel compose.
- Gmail OAuth richiede una Google Cloud app con consent screen. Per dev: test users mode.
- Il cifraggio del token OAuth: usa `cryptography` library (Fernet), chiave derivata da JWT_SECRET + salt fisso per i connector. Non usare JWT_SECRET direttamente come chiave simmetrica.
- ActionAuditLog: MAI aggiungere `ON DELETE CASCADE` sulla FK → PendingAction. Deve sopravvivere alla deletion.
- Bulk approve: chiamare in sequenza (non parallelo) per rispettare rate limit Gmail API.
