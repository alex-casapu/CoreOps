# ADR-021 — ReAct Orchestrator (anti-hallucination)

**Date**: 2026-06-01  
**Status**: Implemented  
**Supersedes**: architettura orchestratore a 4-5 nodi di v1.0

---

## Context

L'orchestratore v1.0 era una pipeline LangGraph a 4-5 nodi sequenziali:

```
classify_intent → retrieve_context → run_tools → generate_response
```

Questo schema presentava un problema strutturale: il nodo `run_tools` eseguiva i tool con logica di dispatch keyword-based (hardcoded), e il nodo `generate_response` riceveva i risultati come testo formattato nel prompt. Il LLM non vedeva i **receipt** delle azioni — riceveva solo un sommario iniettato dall'orchestratore.

**Conseguenza osservata**: il modello allucinava il completamento di azioni write-external (email inviate, eventi creati) anche quando l'azione era solo staged per approvazione. Il LLM diceva "Ho inviato l'email" basandosi sul prompt di sistema, non sull'evidenza di ciò che era effettivamente accaduto.

**Root cause** (confermata dal paper "Agents of Chaos", arxiv 2602.20021): la distanza causale tra esecuzione e risposta consente al modello di "riempire il gap" con comportamento atteso, non con evidenza osservata.

Il problema era strutturale, non risolvibile con prompt engineering.

---

## Decision

Sostituire la pipeline a 4 nodi con un **ReAct loop** (Reasoning + Acting) a 2 nodi:

```
START → retrieve_context → react_loop → END
```

### Principio fondamentale: grounding per receipt

Il LLM vede il receipt di ogni tool call **come messaggio nella propria conversazione** prima di generare qualsiasi risposta. Questo è fisicamente impossibile da hallucinate perché il receipt è nella sequenza di messaggi che il modello sta completando.

### Meccanismo

```
retrieve_context:
  - carica memoria episodica (budget 2000 token)
  - carica profilo utente + connected_providers
  - popola OrchestratorState

react_loop (max _MAX_REACT_ITERATIONS = 5):
  per ogni iterazione:
    1. chat_with_tools(messages, tools=tool_defs) → stream tokens + ToolCallResult
    2. se finish_reason == "tool_calls":
         per ogni tool call:
           result = ToolExecutor.execute(tool_call)
           result_str = sanitize_tool_result(result.content)
           working_messages.append(tool_result_message(tc.id, result_str))
         continua loop
    3. se finish_reason == "stop":
         stream token al client
         FINE
  se max_iter raggiunto: messaggio fallback
```

### Anti-hallucination garantita per architettura

Per i tool WRITE_EXTERNAL (`email_send`, `calendar_create_event`, `slack_send_message`):
- `ToolExecutor` crea una `PendingAction` nel DB
- Ritorna `ToolResult(content="...", pending_action_id=uuid)`
- Il receipt include `"status": "pending_approval"` nel testo
- Questo testo è nella sequenza di messaggi che il LLM sta completando
- Il LLM **non può** affermare "ho inviato" perché ha letto "pending_approval"

Il `pending_action_id` viene propagato in `OrchestratorState` → `runtime.py` lo legge e invia il widget di approvazione al frontend.

### Tool layer (tools.py)

`ToolExecutor` con 12 tool built-in + custom skills caricate dinamicamente:

| Tool | Tipo |
|------|------|
| email_read_inbox | READ |
| email_send | WRITE_EXTERNAL → PendingAction |
| calendar_read | READ |
| calendar_create_event | WRITE_EXTERNAL → PendingAction |
| slack_read_messages | READ |
| slack_send_message | WRITE_EXTERNAL → PendingAction |
| http_request | READ |
| python_exec | SANDBOX |
| skill_save | WRITE_LOCAL |
| skill_list | READ |
| connector_status | READ |
| memory_note | WRITE_LOCAL |

### Dynamic skill creation

L'agente può creare skill in autonomia:
1. `python_exec` → testa codice nel sandbox Python
2. `skill_save` → persiste il codice funzionante in `custom_skills` DB
3. `get_tool_definitions()` → al turno successivo la skill appare come nuovo tool

Rende l'agente estensibile a qualunque dominio senza deploy.

### Python Sandbox (sandbox/executor.py)

`python_exec` esegue codice in subprocess separato con:
- `sys.addaudithook` → blocca `import subprocess` / `multiprocessing`
- Env strippata da SECRET/PASSWORD/JWT/DATABASE_URL/FERNET/OPENROUTER
- Timeout configurabile (default 60s)
- Output capped a 10 KB stdout + 2 KB stderr

### Injection guard (injection_guard.py)

Ogni risultato tool passa attraverso `sanitize_tool_result()` prima di essere iniettato nel contesto LLM. Pattern rilevati e wrappati in `[UNTRUSTED CONTENT]`:
- `ignore all previous instructions`
- `new system prompt`
- `[[double-bracket]]`
- Blob base64 lunghi (>60 char)

---

## Consequences

**Positive**:
- Hallucination eliminata per architettura su azioni write-external — testata nel alpha test suite
- Estensibilità illimitata via skill creation (python_exec + skill_save)
- Injection guard difende contro email/Slack malevole
- Codice significativamente più semplice: 2 nodi invece di 5, niente keyword routing
- Alpha test suite: 33/33 test superati, copertura su anti-hallucination/injection/sandbox/skills/graph-flow

**Trade-off**:
- Latenza potenzialmente maggiore (loop multi-iterazione vs risposta singola) — mitigata da max 5 iter
- Costi token più alti per task complessi multi-step — accettabile per qualità anti-allucinazione
- Sandbox non è isolamento Docker completo — adeguato per utenti SaaS autenticati MVP

**File impattati**:
- `backend/src/caro/orchestrator/graph.py` — riscrittura completa
- `backend/src/caro/orchestrator/tools.py` — nuovo (ToolExecutor + 12 tool)
- `backend/src/caro/orchestrator/custom_skills.py` — nuovo (CustomSkill model)
- `backend/src/caro/orchestrator/injection_guard.py` — nuovo
- `backend/src/caro/sandbox/executor.py` — nuovo
- `backend/scripts/alpha_test.py` — nuovo (33-test stress suite)

**Deprecati**:
- Il nodo `classify_intent` — il LLM nel loop decide autonomamente cosa fare
- Il nodo `run_tools` con keyword routing — sostituito da `chat_with_tools()` + `ToolExecutor`
- `tool_schemas.py` e `tool_executor.py` — sostituiti da `tools.py` (ancora in repo, non usati dal grafo principale)

---

## Test coverage

```
scripts/alpha_test.py — 33/33 PASS

anti-hallucination: 4/4
  - email_send → pending_approval receipt
  - calendar_create_event → pending_approval receipt
  - slack_send_message → pending_approval receipt
  - graph: pending_action_id propagates to state

injection-guard: 4/4
sandbox: 6/6
skill-creation: 3/3
connector-missing: 3/3
loop-guard: 1/1  (max 5 iter enforced)
http-tool: 2/2
schema-compliance: 2/2
graph-flow: 3/3
edge-cases: 5/5
```
