# Architecture Document — v2.1

> **Stato**: in evoluzione (MVP live, fase di hardening agente)
> **Data ultima modifica**: giugno 2026
> **Owner**: Alex
> **Versione**: 2.1 (da v2.0 — Composio per-user OAuth + deployment VPS singola)
> **Riferimento prodotto**: `01-product-definition.md`
> **ADR implementazione**: `docs/decisions/`

---

## Changelog v2.0 → v2.1

| Area | Cambiamento |
|------|-------------|
| **Composio** | Architettura ribaltata: da server-side API key condivisa a **per-user OAuth**. Ogni utente connette i propri account (GitHub, Notion, ecc.) tramite Composio OAuth. L'agente usa `user_id` su ogni chiamata. (ADR-022) |
| **Tool Layer** | 12 tool built-in + **~23 tool Composio dinamici** caricati per toolkit abilitato. Selezione azioni prioritarie per toolkit (no più alphabetical luck). |
| **OAuth flow inline** | `ComposioConnectionRequiredError` → `initiate_connection` → widget "Connetti [app]" direttamente in chat, senza redirect a pagine esterne. |
| **Connector Router** | Nuovi endpoint: `GET /api/connectors/composio/{toolkit}/authorize` e `GET /api/connectors/composio/callback`. Rimossi endpoint vecchi (modello API key per utente, errato). |
| **Deployment** | Chiarita architettura di produzione: singola VPS sufficiente per web + mobile + backend. Identificati URL hardcoded da risolvere prima del deploy. |
| **ADR** | ADR-020 → Implementato. Aggiunto ADR-022. |

## Changelog v1.0 → v2.0

| Area | Cambiamento |
|------|-------------|
| **Orchestrator** | Pipeline a 4 nodi sostituita con ReAct loop a 2 nodi (ADR-021) |
| **Skill Engine** | Da "stub hardcoded" a motore dinamico: l'agente crea skill con `python_exec` + `skill_save` |
| **Python Sandbox** | Nuovo componente `sandbox/executor.py` — esecuzione codice Python isolata |
| **Injection Guard** | Nuovo modulo `injection_guard.py` — sanitizzazione output tool prima di iniezione in LLM |
| **Tool Layer** | `tools.py` — 12 tool built-in + custom skill dinamici caricate dal DB |
| **Data model** | Aggiunta tabella `custom_skills` (CustomSkill model) |
| **ADR** | Aggiunti ADR-015 → ADR-021 (vedi `docs/decisions/`) |

---

## Indice

1. [Le invarianti del sistema](#1-le-invarianti-del-sistema)
2. [Componenti logici](#2-componenti-logici)
3. [Flussi end-to-end](#3-flussi-end-to-end)
4. [Modello dati](#4-modello-dati)
5. [Architectural Decision Records](#5-architectural-decision-records-adr)
6. [Rischi tecnici e mitigazioni](#6-rischi-tecnici-e-mitigazioni)
7. [Stack tecnologico](#7-stack-tecnologico)

---

## 1. Le invarianti del sistema

Le 7 regole che il sistema deve rispettare **sempre**. Se violate, il prodotto si rompe a prescindere dall'implementazione.

### Invariante 1 — Identità singola, cross-canale
Per un dato utente esiste **una sola identità logica** e **una sola conversazione persistente**, indipendentemente dal canale di accesso (web, mobile in v2, voce in v2).

> **Verifica**: test E2E che fa login da due browser, scrive da uno, legge dall'altro, verifica continuità contesto.
> **Crepa**: race condition su scritture concorrenti da due device → locking ottimistico + last-write-wins server-side.

### Invariante 2 — Nessuna azione esterna senza approvazione esplicita (MVP)
Nessun side effect verso il mondo esterno (mail inviata, evento creato in calendario altrui, messaggio mandato) può avvenire senza un **acknowledgment esplicito** dell'utente nella sessione corrente o tramite policy scritta.

> **Implementazione attuale**: tutti i tool `WRITE_EXTERNAL` (`email_send`, `calendar_create_event`, `slack_send_message`) creano una `PendingAction` e restituiscono `{"status": "pending_approval"}` — il LLM vede il receipt prima di rispondere all'utente e **non può affermare** di aver completato l'azione. Garantito dall'architettura ReAct (ADR-021).
> **v2**: introduzione autopilot a whitelist come gate parallelo, non modifica del gate esistente.

### Invariante 3 — Uncertainty come comportamento
Il sistema deve **comportarsi in modo diverso** in presenza di segnali oggettivi di incertezza (ambiguità referenziale, mancanza di precedenti, conflitti, outlier, alto rischio).

Comportamenti permessi in caso di incertezza:
- Dichiarare l'assunzione esplicita
- Chiedere disambiguazione
- Mostrare la provenance
- Escalare a verifica secondaria (LLM-as-judge)
- Astenersi dall'azione

**Mai** il sistema espone uno score numerico di confidenza all'utente.

> **Verifica**: eval set su pattern di incertezza (ambiguità referenziale, primo contatto, conflitto fatti, outlier sentiment) in CI.

### Invariante 4 — Memoria write-through asincrona
Ogni interazione produce side effect di scrittura nella memoria (episodica + semantica), ma queste scritture **non bloccano mai la risposta all'utente**.

> **Verifica**: SLO p95 < 2 secondi sugli endpoint critici; monitoring sulla dead letter queue.
> **Eccezione**: per scritture "esplicite" dell'utente ("ricordati che..."), il tool `memory_note` è sincrono ma leggero.

### Invariante 5 — Privacy Router unico punto di uscita verso LLM
Nessun componente del sistema può chiamare direttamente un LLM. Tutte le chiamate passano per il **Privacy Router**, che applica le policy del tier e marca/anonimizza i payload.

> **Verifica**: lint rule + test CI che blocca `import anthropic|openai|...` da qualsiasi modulo eccetto `privacy_router/client.py`.

### Invariante 6 — Multi-tenancy day-1
Ogni risorsa nel database porta `tenant_id` e ogni query è filtrata per tenant via **Postgres Row-Level Security**, non via query manuale.

> **Verifica**: test cross-tenant (utente tenant A prova a leggere risorse tenant B → fail).

### Invariante 7 — Provenance su tutti gli output
Per ogni output (risposta, draft, suggerimento, fatto in memoria), il sistema può rispondere alla domanda "**da dove viene questa info?**" tracciando indietro fino alle sorgenti.

> **Strategia**: provenance dettagliata sui Fact semantici, leggera sugli Episode.

---

## 2. Componenti logici

12 componenti logici. Nel MVP vivono tutti dentro un singolo processo FastAPI (monolite modulare). La separazione è organizzativa, non di deployment.

### Mappa

```
[Canale Web]
     │
     ▼
[1. Channel Gateway] ──▶ [2. Identity & Session]
     │                        │
     ▼                        ▼
[3. Conversation Service]
     │
     ▼
[4. Orchestrator — ReAct Loop]
     │   ┌─────────────────────────────────┐
     │   │  retrieve_context               │
     │   │       ↓                         │
     │   │  react_loop (max 5 iter)        │
     │   │    LLM ──▶ tool_call? ──▶ yes   │
     │   │              │        ←─ result │
     │   │              ↓ no               │
     │   │         text response           │
     │   └─────────────────────────────────┘
     │
     ├──▶ [5. Memory Service]
     │
     ├──▶ [6. Dynamic Skill Engine]  (python_exec + skill_save)
     │           │
     │           ▼
     │       [7. Custom Skill Registry]  (custom_skills table)
     │
     ├──▶ [8. Tool Layer] ──▶ [9. MCP Connector Layer]
     │         │
     │         ▼
     │    [12. Python Sandbox]
     │
     ├──▶ [10. Privacy Router] ──▶ LLM Providers
     │
     └──▶ [11. Action Approval Gate] ──▶ User confirmation UI
```

### Tabella riepilogativa

| # | Componente | Responsabilità | Invarianti custodite |
|---|------------|---------------|----------------------|
| 1 | **Channel Gateway** | Punto d'ingresso, normalizzazione `IncomingMessage` | 1 |
| 2 | **Identity & Session** | Auth, tenant, privacy tier; arricchimento session context | 5, 6 |
| 3 | **Conversation Service** | Timeline persistente cross-canale | 1 |
| 4 | **Orchestrator — ReAct Loop** | LangGraph 2-nodi: recupera contesto → loop reasoning+acting | 2, 3, 4 |
| 5 | **Memory Service** | Episodic (vector) + Semantic (modello logico grafo) + Procedural | 4, 7 |
| 6 | **Dynamic Skill Engine** | L'agente crea skill Python tramite `python_exec` + `skill_save` | (supporto) |
| 7 | **Custom Skill Registry** | Catalogo skill create dall'agente, caricate come tool al prossimo turno | (supporto) |
| 8 | **Tool Layer** | 12 tool built-in + custom skill; dispatch, risultati sanitizzati | 2 |
| 9 | **MCP Connector Layer** | Integrazioni esterne via Model Context Protocol | (supporto) |
| 10 | **Privacy Router** | Routing LLM con policy tier | 5 |
| 11 | **Action Approval Gate** | Coda persistente conferme umane | 2 |
| 12 | **Python Sandbox** | Esecuzione isolata codice agente; audit hook subprocess; env isolation | (sicurezza) |

### Dettaglio operativo per componente

**1. Channel Gateway**
Riceve HTTP/WebSocket, normalizza in `IncomingMessage` (user_id, channel, content, content_type, timestamp). Niente intelligenza, solo formato.

**2. Identity & Session Service**
Auth via Better Auth (self-hosted). Arricchisce ogni richiesta con `{user_id, tenant_id, privacy_tier, active_connectors, locale}` che viaggia in tutto il sistema.

**3. Conversation Service**
Timeline append-only su Postgres. Recupera contesto recente (ultimi N messaggi), passa all'Orchestrator, persiste la risposta.

**4. Orchestrator — ReAct Loop** *(aggiornato v2.0)*

Architettura LangGraph a **2 nodi** (sostituisce la pipeline a 4-5 nodi della v1.0):

```
START → retrieve_context → react_loop → END
```

**`retrieve_context`**: carica memoria episodica (budget 2000 token), profilo utente, provider connessi. Popola `OrchestratorState`.

**`react_loop`**: ciclo Reasoning + Acting (max `_MAX_REACT_ITERATIONS = 5`):
1. Chiama `privacy_router.chat_with_tools()` con il set di tool disponibili
2. Il LLM risponde con: tool call oppure testo
3. Se tool call → `ToolExecutor.execute()` → receipt sanitizzato → append ai messaggi → prossima iterazione
4. Se testo → stream al client → fine

**Anti-hallucination garantita per architettura**: il LLM vede il receipt del tool (incluso `"status": "pending_approval"` per i WRITE tool) **prima** di comporre la risposta all'utente. Non può affermare di aver completato un'azione che non è ancora avvenuta.

**Stato orchestratore** (`OrchestratorState`):
```python
{
    "messages": list[dict],
    "tenant_id_str": str,
    "user_id_str": str,
    "memory_context": str | None,
    "connected_providers": list[str],
    "pending_action_id": str | None,   # UUID del PendingAction creato, se esiste
    "connection_required": dict | None, # {category, toolkit, providers, redirect_url}
    "is_subagent": bool,               # guard per delegazione futura (ADR-019)
    "composio_schemas": list[dict],    # tool Composio caricati per questo turno (ADR-022)
    "response_content": str,
    "call_stats": CallStats | None,
}
```

**5. Memory Service**
Tre store concettuali, tutti su Postgres nel MVP:
- **Episodic** — pgvector con HNSW per similarity search, compressi a 2000 token per turno
- **Semantic (People Graph)** — tabelle relazionali `Entity`/`Relationship`/`Fact` (no graph engine MVP)
- **Procedural** — key-value strutturato per preferenze (`UserProfile`)

Sub-componente **Memory Extractor**: agent LLM specializzato che processa episodi via job queue (Procrastinate) ed estrae fatti.

**6. Dynamic Skill Engine** *(nuovo in v2.0)*

L'agente non ha skill hardcoded per ogni dominio — può **creare skill in autonomia**:
1. Usa `python_exec` per sperimentare codice Python (sandbox isolato)
2. Una volta verificato che il codice funziona, usa `skill_save` per persistere la skill
3. Al prossimo turno, la skill appare come nuovo tool nel set disponibile

Questo rende l'agente estensibile a qualunque dominio senza modifiche al codice — basta scrivere Python.

**7. Custom Skill Registry** *(aggiornato in v2.0)*

Tabella `custom_skills` su Postgres con RLS. Campi: `skill_name`, `description`, `code`, `parameters_schema`, `execution_count`, `last_used_at`. Unique su `(user_id, skill_name)`.

`get_tool_definitions(db, user_id, tenant_id)` ritorna built-in tool + custom skill come schemi OpenAI-compatibili.

**8. Tool Layer** *(aggiornato in v2.1)*

`tools.py` — `ToolExecutor` con 12 tool built-in + tool Composio dinamici:

| Tool | Tipo | Descrizione |
|------|------|-------------|
| `email_read_inbox` | READ | Legge email recenti (via skill triage) |
| `email_send` | WRITE_EXTERNAL | Crea PendingAction email |
| `calendar_read` | READ | Legge eventi calendario |
| `calendar_create_event` | WRITE_EXTERNAL | Crea PendingAction evento |
| `slack_read_messages` | READ | Legge messaggi Slack recenti |
| `slack_send_message` | WRITE_EXTERNAL | Crea PendingAction Slack |
| `http_request` | READ | HTTP GET/POST verso URL arbitrari |
| `python_exec` | SANDBOX | Esegue Python nel sandbox (ADR-021) |
| `skill_save` | WRITE_LOCAL | Persiste skill nel Custom Skill Registry |
| `skill_list` | READ | Lista skill salvate dall'agente |
| `connector_status` | READ | Stato connettori attivi |
| `memory_note` | WRITE_LOCAL | Salva fatto in memoria persistente |
| `GITHUB_*`, `NOTION_*`, `LINEAR_*`, … | READ/WRITE | Tool Composio per-user dinamici (ADR-022) |

I tool Composio (~23 azioni selezionate da `_PRIORITY_ACTIONS`) vengono caricati all'avvio del `react_loop` tramite `get_composio_tool_schemas()` e aggiunti a `tool_defs`. L'agente li vede come tool nativi. Quando li chiama, `ToolExecutor._composio_action` passa `user_id=str(self._user_id)` — Composio usa quel valore per recuperare il token OAuth dell'utente specifico.

**OAuth fallback inline**: se l'utente non ha connesso quell'app, `execute_composio_action` solleva `ComposioConnectionRequiredError` → `initiate_connection` avvia il flusso OAuth → il tool ritorna `ToolResult(connection_required={...})` → il grafo inietta il widget di connessione direttamente nella chat.

**Injection guard**: ogni risultato tool passa attraverso `sanitize_tool_result()` prima di essere iniettato nel contesto LLM (ADR-015).

**9. MCP Connector Layer**
Gmail, Google Calendar, Outlook, IMAP, Slack — server MCP isolati. OAuth token cifrati con Fernet. Distinto da Composio: MCP è il layer per i connettori "core" (email, calendario, Slack). Composio è il layer per le 100+ integrazioni di produttività esterne (GitHub, Notion, Linear, ecc.).

**10. Privacy Router**
Unico modulo autorizzato a importare SDK LLM. Metodo chiave: `chat_with_tools()` — stream content tokens E accumula tool calls in `ToolCallResult`. Due tier: ECONOMY (sintesi, intent) e PREMIUM (composizione, reasoning complesso).

**11. Action Approval Gate**
Pending action persistite come entità di prima classe. UI dedicata con bulk approve, filtering, prioritizzazione. Esecuzione effettiva solo dopo approval; tutto loggato su `ActionAuditLog` immutabile.

**12. Python Sandbox** *(nuovo in v2.0)*

`sandbox/executor.py` — esecuzione codice Python agente in subprocess isolato:
- **Audit hook** (`sys.addaudithook`): blocca `import subprocess` / `multiprocessing`
- **Env isolation**: strisce variabili host contenenti `SECRET`, `PASSWORD`, `DATABASE_URL`, `JWT`, `FERNET`, `OPENROUTER` — inietta solo token connector esplicitamente richiesti
- **Timeout configurabile** (default 60s, max 120s)
- **Output cap**: stdout 10 KB, stderr 2 KB
- **Allowlist implicita**: `requests`, `httpx`, `imaplib`, `smtplib`, `json`, `re`, `datetime`, ecc.

> **Nota sicurezza**: sandbox "best-effort" per ambiente SaaS autenticato. Non sostituisce Docker/gVisor per isolamento completo. Previene i vettori di escape più comuni (process spawning, lettura env host).

---

## 3. Flussi end-to-end

### Scenario A — "Riassumimi le mail di oggi"
Lettura + sintesi, **nessuna azione esterna**.

1. Channel Gateway riceve, normalizza
2. Identity & Session arricchisce con session_context
3. Conversation Service persiste, recupera ultimi 20 msg, passa all'Orchestrator
4. `retrieve_context`: carica memoria episodica + profilo + `connected_providers=["gmail"]`
5. `react_loop` iterazione 1: LLM chiama `email_read_inbox` → Tool Layer → MCP Gmail → lista email triagiate
6. Receipt sanitizzato iniettato nei messaggi
7. `react_loop` iterazione 2: LLM genera risposta testuale → streaming SSE al client
8. **In parallelo async**: job `extract_facts` aggiorna memoria

**Latenza tipica**: 6-12 secondi (streaming inizia a ~2s).

### Scenario B — "Rispondi a Marco che ok per martedì alle 15" *(aggiornato v2.0)*

1. → 3. Come sopra
4. `retrieve_context`: carica contesto + `connected_providers=["gmail"]`
5. `react_loop` iter 1: LLM chiama `email_read_inbox` per trovare il thread con Marco
6. Receipt con lista email → iter 2: LLM chiama `email_send` con bozza composta
7. `email_send` crea `PendingAction` nel DB, ritorna receipt:
   ```json
   {
     "status": "pending_approval",
     "action_id": "uuid",
     "to": "marco@...",
     "subject": "Re: ...",
     "message": "Email draft created. NOT sent yet. Approve in the widget."
   }
   ```
8. `pending_action_id` viene persistito in `OrchestratorState`
9. `react_loop` iter 3: LLM vede il receipt → genera risposta "La bozza è pronta, la trovi qui sotto per approvazione"
10. `runtime.py` legge `state.pending_action_id` → invia approval widget al frontend

**Invariante 2 rispettata per architettura**: il LLM ha letto `"pending_approval"` prima di rispondere — non può dire "ho inviato".

### Scenario C — "Organizzami un viaggio a Milano il 5 marzo"
Workflow multi-step con tool iterativi.

1. → 4. Come sopra
5. `react_loop`: sequenza di tool call (calendar_read, http_request per trasporti, memory_note per preferenze viaggio)
6. Ogni receipt alimenta il reasoning del turno successivo
7. Ultimo step: `calendar_create_event` → PendingAction per approvazione
8. UI mostra piano con card approvazione evento

**Costo tipico**: 0.15-0.35€ (più iterazioni → più token).

### Scenario D — "Chi è Marco Bianchi?"
Query memoriale pura — zero tool call.

1. → 4. Come sopra (contesto episodico include interazioni con Marco)
5. `react_loop` iter 1: LLM risponde direttamente dal contesto in memoria
6. **Nessun tool call** — il Memory Service ha già iniettato il contesto rilevante

**Caso "non lo conosco"**: risposta onesta + offerta di ricerca via `http_request`.

### Scenario F — "Che repo ho su GitHub?" *(nuovo in v2.1 — Composio OAuth inline)*

1. → 4. Come sopra
5. `react_loop` iter 1: LLM chiama `GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER` (tool Composio)
6. `ToolExecutor._composio_action` chiama `execute_composio_action(api_key, action, args, user_id=str(user.id))`
7. **Se l'utente ha già connesso GitHub**: Composio restituisce la lista repo → iter 2: risposta testuale
8. **Se l'utente non ha ancora connesso GitHub**:
   - Composio solleva `ComposioConnectionRequiredError(toolkit="github")`
   - `_composio_action` chiama `initiate_connection(api_key, "github", user_id, callback_url)`
   - Composio `POST /api/v3/connected_accounts/link` → restituisce `redirect_url` (link OAuth one-time)
   - Tool ritorna `ToolResult(connection_required={category:"composio", toolkit:"github", providers:["composio_github"], redirect_url:...})`
   - Il grafo aggiorna `state["connection_required"]`
   - WS handler invia `{type:"connection_required", ...}` al frontend
   - Frontend mostra card "Connetti GitHub" direttamente nel messaggio
   - Utente clicca → popup OAuth Composio → autorizza → Composio salva il token
   - Composio fa redirect a `GET /api/connectors/composio/callback?toolkit=github`
   - Callback fa redirect a `localhost:3000/settings/connectors?connected=composio_github`
   - Popup posta `{type:"connector_connected", provider:"composio_github"}` alla finestra padre
   - Frontend chiude popup e re-invia automaticamente il messaggio originale

**Isolamento multi-utente**: ogni chiamata Composio porta `user_id` univoco (UUID dell'utente autenticato). Composio usa `(api_key, user_id)` come chiave composita per recuperare il token OAuth. Utenti diversi non possono mai accedere agli account l'uno dell'altro.

### Scenario E — "Crea una skill per scaricare le issue di GitHub" *(nuovo in v2.0)*

1. → 4. Come sopra
5. `react_loop` iter 1: LLM chiama `python_exec` con codice sperimentale (richiesta HTTP a GitHub API)
6. Sandbox esegue → stdout: lista issue in JSON
7. `react_loop` iter 2: codice verificato → LLM chiama `skill_save` con il codice funzionante
8. `skill_save` persiste in `custom_skills` DB → ritorna conferma
9. `react_loop` iter 3: LLM risponde "Ho creato la skill `github_issues`. La prossima volta che vuoi le issue la chiamerò direttamente."
10. Al prossimo turno: `get_tool_definitions()` include la nuova skill come tool aggiuntivo

### Note trasversali su tutti i flussi

- **Streaming end-to-end via SSE** — `_TokenQueue` è un async generator drain-able mentre il grafo gira
- **Max 5 iterazioni** per turno — protezione contro loop infiniti (`_MAX_REACT_ITERATIONS`)
- **Injection guard su ogni tool result** — `sanitize_tool_result()` wrappa contenuto sospetto in `[UNTRUSTED CONTENT]`
- **Connector missing** → `connection_required` in state → frontend mostra widget di connessione
- **CallStats accumulate** attraverso tutte le iterazioni del loop → cost tracking preciso

---

## 4. Modello dati

### Principio
**Tutto su PostgreSQL self-hosted** nel MVP. Estensioni: `pgvector`, `pg_partman`. Niente Neo4j, Qdrant, Redis dedicato.

### Entità per dominio

**Identity & Tenancy**
- `Tenant` — workspace (Pro = 1 utente, Business = N utenti)
- `User` — individuo
- `Connector` — integrazione attiva (Gmail/GCal/…), OAuth token cifrato Fernet
- `PrivacyPolicy` — policy applicabile per tenant

**Conversation**
- `Conversation` — thread persistente
- `Message` — singolo turno (append-only, partizionato per mese)
- `MessageTrace` — debug trace (sampling possibile)

**Memory**
- `Episode` — evento per recupero semantico (con embedding pgvector)
- `Entity` — persona/azienda/progetto (relazionale nel MVP, no graph engine)
- `Relationship` — relazione tra entità
- `Fact` — fatto strutturato su un'entità (proprietà + provenance dettagliata)
- `UserProfile` — preferenze osservate (key-value strutturato)

**Skills & Actions**
- `CustomSkill` — skill Python creata dall'agente (user_id, skill_name, description, code, parameters_schema, execution_count) — **nuovo v2.0**
- `PendingAction` — coda azioni write-external in attesa (action_type, payload, risk_level)
- `ActionAuditLog` — log immutabile esecuzioni

**Operations**
- `Job` — metadata task asincroni (state vivente su Procrastinate)
- `LLMCallLog` — log chiamate LLM (cost tracking, aggregato post-90gg)
- `Event` — eventi di sistema (analytics interni + feedback inferito)

### Relazioni chiave

```
Tenant 1───* User 1───* Connector
              │
              * Conversation 1───* Message 1───* MessageTrace
              │
              * Episode (pgvector)
              │
              * Entity ←──┐
              │     │     │
              │     * Fact│
              │           │
              │       * Relationship (entity↔entity) ──┘
              │
              * CustomSkill           ← nuovo v2.0
              │
              * PendingAction ──── 1 ActionAuditLog
              │
              * UserProfile

Tenant ── 1 PrivacyPolicy
```

### Decisioni di persistenza

| Dominio | Persistenza | Note |
|---------|------------|------|
| Identity/Tenancy | Postgres relational + RLS | OAuth token cifrati Fernet a riposo |
| Conversation Messages | Postgres append-only + `pg_partman` | Partizionato per mese |
| Episodic Memory | Postgres + pgvector HNSW | Embedding 1536-dim, budget 2000 token per prompt |
| Semantic Memory | Postgres relational | **No graph engine MVP** (modello logico grafo via tabelle) |
| Procedural Memory | Postgres key-value strutturato | `confidence_signal` come oggetto, **non numero** |
| Custom Skills | Postgres relational + RLS | **Nuovo v2.0** — unique (user_id, skill_name) |
| Pending Actions | Postgres relational | Audit log immutabile separato |
| LLM Call Log | Postgres, aggregato post-90gg | Cost tracking per utente |

### Decisioni trasversali

- **Soft delete** (`deleted_at`) ovunque tranne `ActionAuditLog` (immutabile) e `LLMCallLog` (aggregato dopo 90gg)
- **Hard delete via GDPR job** dedicato, super-admin visibile, audit anonimizzato non cancellato
- **jsonb** per campi flessibili e non-query-critical; **colonne dedicate** per campi indicizzati/aggregati
- **Versioning esplicito** su `CustomSkill` (execution_count + last_used_at); **append-only** su Message/Episode

### Soffitto previsto
~5000-10000 utenti attivi su singolo Postgres. Oltre: prima migrare vector store dedicato, poi graph engine.

---

## 5. Architectural Decision Records (ADR)

Gli ADR architetturali principali (001-015) sono documentati in questa sezione.
Gli ADR di implementazione (016+) sono in `docs/decisions/`.

### Tema A — Tecnologie core

#### ADR-001 — Python + FastAPI come backend
**Decisione**: Python 3.12 + FastAPI.
**Motivazione**: ecosistema AI/agenti Python-first (LangGraph, MCP SDK, Anthropic/OpenAI). FastAPI async-native + Pydantic.
**Alternative scartate**: TypeScript/Node (ecosistema agentico immaturo), Go (no ecosystem AI).
**Quando riconsidererei**: mai, salvo cambio radicale dello stack agentico.

#### ADR-002 — PostgreSQL self-hosted come unico database
**Decisione**: Postgres 16 in container Docker sul VPS, con pgvector + pg_partman. PgBouncer per pooling. Backup quotidiani su object storage S3-compatible separato.
**Motivazione**: coerenza con stack self-hosted, zero costi nascosti, zero lock-in, data residency UE controllata. Postgres regge milioni di righe per tabella.
**Alternative scartate**: Supabase managed, Neon, AWS RDS.
**Quando riconsidererei**: quando il carico richiede DB su VPS separato, o quando Enterprise richiede SLA database-grade certificati.

#### ADR-003 — LangGraph + wrapper di isolamento
**Decisione**: LangGraph 0.2.x con wrapper interno. Grafo ridotto a 2 nodi con ReAct loop (v2.0).
**Motivazione**: framework agentico più maturo per pattern supervisor + checkpointing su Postgres. Il ReAct loop è più semplice e anti-allucinatorio rispetto alla pipeline originale.
**Alternative scartate**: Pydantic AI (giovane), custom state machine, AutoGen/CrewAI.
**Aggiornamento v2.0**: pipeline 4-nodi sostituita da loop 2-nodi (vedi ADR-021).

#### ADR-004 — MCP come standard per tutti i connettori
**Decisione**: Model Context Protocol di Anthropic come standard unico.
**Motivazione**: modulare per design, ecosystem in crescita, possibilità di sfruttare server pubblici.
**Alternative scartate**: wrapper Python custom, LangChain Tools.
**Quando riconsidererei**: se MCP non viene adottato dall'industria entro 12-18 mesi.

### Tema B — Architettura del sistema

#### ADR-005 — Monolite modulare nel MVP
**Decisione**: tutti i componenti come moduli Python in un unico processo FastAPI, repository unico, deploy unico.
**Motivazione**: microservizi richiedono ops mature impraticabili per team di 1+1 part-time.
**Alternative scartate**: microservizi (rifiutato), serverless functions (cold start + complessità stato).
**Quando riconsidererei**: quando un componente richiede risorse molto diverse (es. GPU) o team >4-5.

#### ADR-006 — Multi-tenancy day-1 via Postgres RLS
**Decisione**: RLS con `tenant_id` come variabile di sessione Postgres. Policy attive su tutte le tabelle multi-tenant, inclusa `custom_skills`.
**Motivazione**: elimina la classe di bug "ho dimenticato il filtro tenant".
**Alternative scartate**: filtro applicativo (rischioso), database per tenant (scala male).
**Quando riconsidererei**: per tenant Enterprise specifici con database dedicato (architettura ibrida).

#### ADR-007 — Privacy Router come unico punto LLM
**Decisione**: modulo `privacy_router/client.py` è il solo file autorizzato a importare SDK LLM. Lint rule + CI check enforced.
**Motivazione**: garantisce che il tier hybrid futuro si aggiunga cambiando un solo file.
**Alternative scartate**: convenzione documentata senza enforcement.
**Quando riconsidererei**: mai. Invariante non negoziabile.

#### ADR-008 — Action Approval Gate come superficie utente di prima classe
**Decisione**: pending action sono entità di prima classe (tabella dedicata, UI dedicata, sezione persistente).
**Motivazione**: il pattern inline funziona per azioni singole ma fallisce per batch. Una superficie persistente permette filtering, bulk approve.
**Alternative scartate**: solo approval inline (insufficiente per volumi).
**Quando riconsidererei**: se telemetria mostra <5% accesso alla vista "pending".

### Tema C — Dati e memoria

#### ADR-009 — pgvector + tabelle relazionali, niente graph engine nel MVP
**Decisione**: episodic via pgvector HNSW; semantic (people graph) come tabelle relazionali `Entity`/`Relationship`/`Fact`; procedural come key-value.
**Motivazione**: query MVP sono 1-hop, SQL le gestisce bene. Graph engine introduce complessità operativa non giustificata.
**Alternative scartate**: AGE da subito, Neo4j da subito, Mem0/Zep managed.
**Migrazione futura**: ~3-5 giorni se i trigger osservabili lo richiederanno.

#### ADR-010 — Provenance differenziata
**Decisione**: provenance dettagliata (array `source_refs` strutturati) sui Fact; provenance leggera (`source_type` + `source_id`) sugli Episode.
**Motivazione**: bilanciare valore vs costo storage.
**Quando riconsidererei**: Enterprise tier con audit forense completo richiesto.

### Tema D — Infrastruttura e operatività

#### ADR-011 — Self-hosting su VPS Hetzner UE
**Decisione**: VPS Hetzner Cloud (CCX23 o CAX31, ~30€/mese), Docker Compose, Caddy reverse proxy con TLS automatico Let's Encrypt.
**Motivazione**: riduce costi da 150-300€/mese a 30-60€. Elimina lock-in. Data residency UE garantita.
**Alternative scartate**: Stack Managed completo, AWS EC2 raw, Kubernetes su VPS.
**Migrazione AWS pianificata**: per il primo cliente Enterprise che lo richiede. Docker → Docker, ~1 settimana di reconfig.

#### ADR-012 — Procrastinate (Python, Postgres-backed) come job queue
**Decisione**: Procrastinate come job queue/scheduler.
**Motivazione**: niente sistema in più (Postgres c'è già), niente costi extra, niente lock-in, transazionalità integrata.
**Alternative scartate**: Inngest (managed esterno), Celery+Redis (Redis extra), Temporal (overkill).

#### ADR-013 — Sentry self-hosted + Grafana/Loki/Prometheus
**Decisione**: stack open-source self-hosted per error tracking, logging aggregato, metriche.
**Motivazione**: standard ben documentato, costo software 0€, controllo totale dei log (importante per GDPR).
**Costo**: ~5-10€/mese di risorse extra sul VPS.

#### ADR-014 — Auth: Better Auth (self-hosted)
**Decisione**: Better Auth open source self-hosted. Stato: implementato.
**Motivazione**: chiude il deferred da v1.0. Integrazione Python/Next.js più semplice rispetto all'alternativa custom. OAuth Google + Microsoft inclusi.
**Precedente stato**: deferred post-consulenza security.

#### ADR-015 — Disciplina operativa minima per stack self-hosted
**Decisione**: checklist operativa formalizzata, applicata in cicli settimanali/mensili/quadrimestrali.

**Settimanale**: verifica backup, spazio disco, principali alert Grafana.
**Mensile**: pull aggiornamenti container, security patches OS, review query lente, verifica certificati TLS.
**Quadrimestrale**: test completo disaster recovery, audit di security, major version review.

**Costo stimato**: 4-8 ore/mese di lavoro operativo.

### ADR di implementazione (016+)

Gli ADR 016-021 sono in `docs/decisions/`. Riepilogo:

| File | Titolo | Status |
|------|--------|--------|
| [ADR-015*](decisions/20260528-015-tool-visibility-split.md) | Connector-aware tool visibility split + injection guard | **Implementato** |
| [ADR-016](decisions/20260528-016-memory-compression.md) | Hierarchical memory compression (TokenJuice) | Pianificato |
| [ADR-017](decisions/20260528-017-personalization-cache.md) | Structured Personalization Cache | Pianificato |
| [ADR-018](decisions/20260528-018-proactive-auto-fetch.md) | Proactive Auto-fetch (Background Ingestion) | Pianificato |
| [ADR-019](decisions/20260528-019-subagent-delegation.md) | Subagent Delegation | Pianificato |
| [ADR-020](decisions/20260528-020-composio-integration.md) | Composio Integration Layer | **Implementato** |
| [ADR-021](decisions/20260601-021-react-orchestrator.md) | ReAct Orchestrator (anti-hallucination) | **Implementato** |
| ADR-022 | Composio per-user OAuth — isolamento multi-tenant | **Implementato** |

> \* L'ADR-015 in `decisions/` riguarda "tool visibility split" — numero diverso dall'ADR-015 principale (disciplina operativa). Vedi README della cartella decisions/ per la convenzione di numerazione.

### Tabella riepilogativa ADR principali

| # | Tema | Decisione | Stato |
|---|------|-----------|-------|
| 001 | Stack | Python + FastAPI | Chiuso |
| 002 | DB | Postgres self-hosted | Chiuso |
| 003 | Agente | LangGraph + wrapper — ReAct loop | Chiuso (aggiornato v2.0) |
| 004 | Connettori | MCP standard | Chiuso |
| 005 | Architettura | Monolite modulare | Chiuso |
| 006 | Multi-tenancy | RLS Postgres day-1 | Chiuso |
| 007 | LLM | Privacy Router unico | Chiuso |
| 008 | Approval | Action Gate prima classe | Chiuso |
| 009 | Memoria | pgvector, no graph engine MVP | Chiuso |
| 010 | Provenance | Differenziata Fact vs Episode | Chiuso |
| 011 | Infra | Self-hosting Hetzner UE | Chiuso |
| 012 | Job | Procrastinate su Postgres | Chiuso |
| 013 | Monitoring | Sentry self-hosted + Grafana | Chiuso |
| 014 | Auth | Better Auth self-hosted | Chiuso |
| 015 | Ops | Disciplina operativa minima | Chiuso |

---

## 6. Rischi tecnici e mitigazioni

### Area 1 — Rischi di prodotto/UX

#### R1 — Cold start: utente vede sistema "vuoto" e abbandona
**Probabilità**: alta. **Impatto**: alto. **Priorità**: P0.
**Mitigazione**:
- Batch processing iniziale (ultime 4-8 settimane mail) in background dopo OAuth Gmail
- Onboarding interattivo a 4-5 schermate durante l'attesa
- Primo digest già personalizzato

**Monitoring**: time-to-first-meaningful-output <30 min per 95% utenti.

#### R2 — Action Approval Gate fastidioso, utente smette di approvare
**Probabilità**: media-alta. **Impatto**: alto. **Priorità**: P0.
**Mitigazione**:
- Bulk approval con preview
- Categorizzazione automatica per tipo di rischio
- Inferenza pattern per suggerimento whitelist in v2 (autopilot)

**Monitoring**: % azioni approvate/totali, tempo medio review, % abbandono coda.

#### R3 — Memoria sbagliata, assistente diventa inaffidabile
**Probabilità**: alta nei primi mesi. **Impatto**: alto. **Priorità**: P0.
**Mitigazione** (4 layer):
1. Memory Extractor conservativo — "meglio missing che wrong"
2. Fact reconciliation invece di overwrite
3. Memory review pubblica nell'UI
4. Eval set sul Memory Extractor in CI

**Monitoring**: rate correzioni manuali.

### Area 2 — Rischi tecnici di sistema

#### R4 — Latenza LLM frustante
**Probabilità**: alta se mal implementata. **Impatto**: medio-alto. **Priorità**: P0.
**Mitigazione**:
- Streaming end-to-end via SSE — `_TokenQueue` async generator
- Max 5 iterazioni ReAct per turno
- Modello router intelligente (economico per task semplici)
- Pre-caching profili stilistici

**Monitoring**: p50/p95 latency per tipo operazione.

#### R5 — Costi LLM esplodono e mangiano margini
**Probabilità**: certa per utenti pesanti. **Impatto**: alto su business model. **Priorità**: P0.
**Mitigazione**:
- Tiering aggressivo modelli (70% token su economici, 30% su Sonnet)
- Prompt caching Anthropic (-30-50% su input cached)
- Pre-filtering deterministico (-30-40% mail prima dell'LLM)
- Rate limiting per tier con degraded mode soft

**Monitoring**: costo medio per utente vs revenue tier.

#### R6 — VPS Hetzner single point of failure
**Probabilità**: bassa-media. **Impatto**: alto durante l'evento. **Priorità**: P1.
**Mitigazione**:
- Accettato nel MVP (SLA effettivo ~99.5%)
- Backup ferreo restore <2 ore: quotidiano + WAL archiving
- Status page pubblica (Cloudflare Pages statica)
- Runbook disaster recovery testato quadrimestralmente

#### R7 — Memory Extractor backlog
**Probabilità**: media. **Impatto**: medio. **Priorità**: P1.
**Mitigazione**:
- Priorità di coda Procrastinate (job critici > background)
- Batching intelligente (5-10 mail per prompt LLM)
- Comunicazione trasparente nell'UI

#### R11 — Sandbox escape (nuovo v2.0)
**Probabilità**: bassa (agente autenticato). **Impatto**: alto (accesso host). **Priorità**: P1.
**Mitigazione**:
- Audit hook `sys.addaudithook` blocca subprocess/multiprocessing
- Env isolation (zero secret host nel subprocess)
- Timeout 60s + output cap 10KB
- Tutti i tool call loggati (`tool.execute` structlog)
- **Roadmap**: migrazione a Docker sandbox per isolamento completo (quando scala a utenti non-trusted)

**Monitoring**: `sandbox.complete` con exit_code, `sandbox.timeout` per anomalie.

#### R13 — Composio OAuth: isolamento dipende da terza parte (nuovo v2.1)
**Probabilità**: bassa (SaaS affidabile). **Impatto**: alto (cross-user data leakage). **Priorità**: P1.
**Scenario**: Composio ha un bug che, dato `user_id=A`, usa il token OAuth di `user_id=B`.
**Mitigazione**:
- `user_id` in ogni chiamata è l'UUID autenticato da Better Auth — mai input utente
- Fallback `"default"` solo se `user_id is None` — impossibile in produzione (WS richiede auth)
- Se Composio diventa inaffidabile: opzione zero-trust = archiviare il token OAuth localmente nel `Connector` table e passarlo direttamente all'API (bypass Composio storage)
- Monitoraggio: log ogni `composio.action_executed` con `user` prefix, alert su anomalie cross-user

**Nota**: stesso trust model di Zapier, Make, n8n in modalità multi-tenant.

#### R12 — Prompt injection via tool results (nuovo v2.0)
**Probabilità**: media (email/Slack sono fonti untrusted). **Impatto**: alto (hijacking agente). **Priorità**: P0.
**Mitigazione**:
- `injection_guard.py` — `sanitize_tool_result()` su ogni tool output
- Pattern rilevati: `ignore all previous instructions`, `new system prompt`, `[[double-bracket]]`, blob base64 lunghi
- Contenuto flaggato wrappato in `[UNTRUSTED CONTENT]` marker prima di iniettare nel contesto LLM
- Logging `injection_guard.pattern_detected` per monitoring

**Monitoring**: rate `injection_guard.pattern_detected` — spike = campagna injection in corso.

### Area 3 — Compliance e sicurezza

#### R8 — Violazione GDPR
**Probabilità**: media accidentale. **Impatto**: alto. **Priorità**: P0.
**Mitigazione**:
- DPA template pronto day 1
- Processo deletion verificabile con certificato
- Audit log immutabile dal day 1 su `ActionAuditLog`
- Data residency UE (Hetzner Falkenstein)
- Crittografia at-rest Postgres + backup

#### R9 — Vulnerabilità auth
**Probabilità**: tentativi certi, successo se non mitigato. **Impatto**: catastrofico. **Priorità**: P0.
**Mitigazione**:
- Rate limiting login (5 tentativi/15 min)
- MFA obbligatorio per Pro tier
- JWT short-expiry (15 min) + refresh rotation
- Anomaly detection geografica
- Pen test esterno pre-launch

### Area 4 — Operativo

#### R10 — Founder burnout / engineer part-time si stacca
**Probabilità**: alta su 6-12 mesi. **Impatto**: alto. **Priorità**: P1.
**Mitigazione**:
- Documentazione architetturale viva nel repo (ADR, runbook, diagrammi)
- Bus factor diversificato — pair programming + code review
- Disciplina del "una cosa per volta"
- Alpha test suite (`scripts/alpha_test.py`) — 33 test, eseguibile senza infra

### Tabella priorità mitigazione

| # | Rischio | Probabilità | Impatto | Priorità |
|---|---------|-------------|---------|----------|
| R1 | Cold start | Alta | Alto | **P0 MVP** |
| R2 | Approval fastidio | Media-alta | Alto | **P0 MVP** |
| R3 | Memoria sbagliata | Alta | Alto | **P0 MVP** |
| R4 | Latenza LLM | Alta | Medio-alto | **P0 MVP** |
| R5 | Costi LLM | Certa pesanti | Alto biz | **P0 MVP** |
| R6 | VPS downtime | Bassa-media | Alto evento | **P1** |
| R7 | Backlog memoria | Media | Medio | **P1** |
| R8 | GDPR | Media | Alto | **P0 MVP** |
| R9 | Auth vuln | Certi tentativi | Catastrofico | **P0 MVP** |
| R10 | Burnout | Alta 6-12m | Alto | **P1** |
| R11 | Sandbox escape | Bassa | Alto | **P1** |
| R12 | Prompt injection | Media | Alto | **P0** |

---

## 7. Stack tecnologico

| Layer | Scelta | ADR |
|---|---|---|
| Backend | Python 3.12 + FastAPI | 001 |
| Orchestrazione agenti | LangGraph 0.2.x + ReAct loop 2-nodi | 003, ADR-021 |
| Tool layer | `tools.py` — 12 built-in + custom skills | ADR-021 |
| Python sandbox | `sandbox/executor.py` — subprocess isolation | ADR-021 |
| Injection guard | `injection_guard.py` — sanitize_tool_result | ADR-015 (decisions/) |
| Connettori core | MCP server (Gmail, GCal, Outlook, IMAP, Slack) | 004 |
| Integrazioni estese | Composio SDK 0.13.x — GitHub, Notion, Linear, Jira, ecc. (100+ app) | ADR-022 |
| Frontend | Next.js 14+ App Router + Tailwind | (default) |
| Database | PostgreSQL 16 self-hosted Docker | 002 |
| Vector store | pgvector con HNSW (estensione Postgres) | 002, 009 |
| Knowledge graph | Tabelle relazionali (no graph engine MVP) | 009 |
| Job queue / scheduler | Procrastinate (Postgres-backed) | 012 |
| Reverse proxy | Caddy + TLS auto Let's Encrypt | 011 |
| Error tracking | Sentry self-hosted | 013 |
| Logs aggregati | Grafana + Loki + Promtail | 013 |
| Metriche sistema | Prometheus + Node Exporter | 013 |
| Alerting | Grafana → webhook Telegram/email | 013 |
| Auth | Better Auth (self-hosted) | 014 |
| LLM (cloud) | Anthropic Claude + OpenAI (via Privacy Router) | 007 |
| Hosting | Hetzner Cloud (Falkenstein UE) | 011 |
| Backup | Hetzner Storage Box / Backblaze B2 separato | 011, R8 |
| Container | Docker + Docker Compose | 011 |
| Secrets management | Env cifrate Fernet + chiave master | 011 |
| DNS | Cloudflare (gratis) | 011 |

### Costi stimati

**Mensili MVP (escluso LLM)**:
- VPS Hetzner CCX23/CAX31: 30-35€
- Object storage backup: 3-5€
- Dominio: 1€
- Cloudflare DNS: 0€
- **Subtotale infrastruttura: 35-45€/mese**

**LLM API (variabile)**:
- 5-20 utenti attivi MVP: 50-200€/mese

**Totale stimato MVP**: 85-245€/mese.

### Deployment su singola VPS (v2.1)

Tutta la piattaforma — web, API, mobile, job worker — può girare su **una sola VPS** con nginx come reverse proxy:

```
Internet (443)
    ↓
Nginx (SSL via Let's Encrypt / Caddy)
    ├── /api/*      → FastAPI uvicorn :8000  (REST + WebSocket)
    └── /*          → Next.js :3000          (web)

App mobile         → stessa VPS, solo /api/*  (Next.js non serve)
Procrastinate      → processo separato, stesso host
Postgres           → container Docker, stesso host (o managed DB)
```

**Prima del deploy in prod**: tutti gli URL `localhost` hardcoded devono diventare variabili d'ambiente (`COMPOSIO_CALLBACK_URL`, `FRONTEND_URL`, `BACKEND_URL`). Attualmente sono in `composio_client.py`, `connector_router.py`, e nei callback Gmail/Slack/GCal.

### Soffitti previsti

- **MVP single VPS**: ~500-1000 utenti attivi
- **Postgres single instance**: ~5000-10000 utenti attivi
- Oltre: scaling orizzontale (load balancer + replica DB), eventualmente migrazione vector store dedicato, eventualmente graph engine

---

## Riferimenti

- Product Definition Document: `01-product-definition.md`
- ADR di implementazione: `docs/decisions/`
- Alpha test suite: `backend/scripts/alpha_test.py` — 33 test, `PYTHONPATH=src uv run python scripts/alpha_test.py`

---

*v2.1 — aggiornato giugno 2026. Composio per-user OAuth implementato. Invarianti 1-7 immutate.*
