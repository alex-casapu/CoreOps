# Settimana 6 — Calendar + Onboarding + Polish + Dogfooding

**Obiettivo**: Aggiungere calendario, finalizzare onboarding cold-start, polish UX, iniziare uso reale come primo utente.

**Invarianti**: tutte (sweep finale di verifica)

**ADR di riferimento**: Rischio R1 (cold start), R4 (latenza), ADR-015 (disciplina operativa)

---

## Acceptance criteria

- [ ] Calendar funziona: list events, create con approval, move con approval
- [ ] Onboarding nuovo utente: connette Gmail → batch processing → primo digest personalizzato in <30 min
- [ ] Pre-filtering deterministico attivo: riduce almeno 30% chiamate LLM su mail triage
- [ ] Alex usa il sistema ogni giorno per 5 giorni di seguito senza tornare a Gmail nudo
- [ ] Dashboard costi visibile a Alex

---

## Task dettagliati

### 6.1 — MCP Calendar server

**Directory**: `backend/mcp_servers/gcal/`

Struttura identica a Gmail. Tools:
- `list_events(date_from, date_to)` — READ_ONLY
- `get_event(event_id)` — READ_ONLY
- `create_event(title, start, end, attendees, location)` — WRITE_EXTERNAL
- `move_event(event_id, new_start, new_end)` — WRITE_EXTERNAL
- `delete_event(event_id)` — WRITE_EXTERNAL (alto rischio, richiede approval extra)

### 6.2 — Skill calendar management

```python
# backend/src/caro/skills/calendar_view.py
async def calendar_view_skill(user_context, date_range) -> CalendarSummary

# backend/src/caro/skills/calendar_schedule.py
async def calendar_schedule_skill(user_context, instruction) -> PendingAction
```

Scenario: `"sposta il meeting di venerdì alle 16 a giovedì alle 15"` → crea PendingAction con dettagli del move.

### 6.3 — Onboarding flow

**File**: `frontend/app/onboarding/page.tsx` (step wizard)

Step 1 — Connetti Gmail: OAuth flow → redirect → successo → next
Step 2 — Connetti Calendar: OAuth flow → optional ma consigliato
Step 3 — Domande iniziali (form):
  - Chi sono le 3-5 persone più importanti con cui lavori?
  - Topic principali su cui vuoi restare aggiornato?
  - Frequenza digest preferita (mattina / sera / entrambe)?
Step 4 — Batch processing in background:
  - Enqueue job `onboarding_batch_process(user_id)`
  - UI mostra progress bar animata con messaggi tipo "sto analizzando le ultime 6 settimane di mail..."
Step 5 — Primo digest: appena il job finisce, mostra il primo digest personalizzato.

### 6.4 — Batch processor onboarding

**File**: `backend/src/caro/jobs/onboarding_batch.py`

```python
@app.task
async def onboarding_batch_process(user_id: str) -> None:
    """
    1. Fetch ultime 4-8 settimane di mail via Gmail MCP
    2. Pre-filtering deterministico
    3. Batch Memory Extractor su ogni gruppo di 5-10 mail
    4. Costruisce entities + facts + UserProfile iniziale
    5. Genera primo digest strutturato
    6. Notifica frontend via WebSocket: {type: "onboarding_complete", digest: {...}}
    """
```

### 6.5 — Pre-filtering deterministico mail

**File**: `backend/src/caro/skills/email_prefilter.py`

Regole deterministiche (no LLM):
- Header `List-Unsubscribe` presente → newsletter/promo
- Header `Precedence: bulk` o `Precedence: list`
- Gmail label `CATEGORY_PROMOTIONS` o `CATEGORY_SOCIAL`
- Dominio mittente in lista blocklist (es. noreply@, notifications@)
- Subject contiene "unsubscribe" / "newsletter" / "promo"

Risultato: scarta 30-40% mail prima ancora di chiamare LLM.
Test: unit test su fixture di mail reali (anonimizzate).

### 6.6 — Dashboard costi

**Endpoint**: `GET /api/admin/costs` (solo per utente con role=owner, verifica nel backend)

Response:
```json
{
  "by_day": [{"date": "2026-05-24", "tokens_in": 12345, "tokens_out": 4567, "cost_usd": 0.45}],
  "by_model": [{"model": "claude-haiku", "cost_usd": 2.30}, ...],
  "total_this_month": 12.50,
  "top_users": [...]
}
```

Pagina frontend: `frontend/app/admin/costs/page.tsx` — grafici semplici (recharts o chart.js).

### 6.7 — Polish UX sweep

Checklist:
- [ ] Error states su ogni form e fetch (nessun crash silenzioso)
- [ ] Loading states su ogni operazione async
- [ ] Empty states con CTA (es. "nessuna mail ancora — connetti Gmail")
- [ ] Mobile responsive (test su 375px)
- [ ] Feedback su azioni eseguite (toast via `sonner`)
- [ ] Titolo automatico conversazione (prime 60 chars del primo messaggio)

### 6.8 — Dogfooding structured

Alex usa il sistema ogni giorno. Bug tracker nel repo: `docs/dogfooding/bugs.md`.

Formato bug:
```
### BUG-NNN — [titolo]
**Data**: YYYY-MM-DD
**Gravità**: critico / alto / medio / basso
**Ripro**: passi per riprodurre
**Impatto**: cosa si rompe
**Fix**: (da riempire dopo)
```

Fine settimana 6: retrospettiva in `docs/dev-log/week-6.md` con:
- Cosa funziona bene
- Cosa non funziona ancora
- Lista bug aperti
- Decision: pronto per beta? Sì/No + motivazione

---

## Note di implementazione

- Il primo digest è il momento più critico per il trust building (Rischio R1). Deve sembrare fatto da un assistente che conosce l'utente, non un riassunto generico.
- La notifica WebSocket per onboarding_complete: usa lo stesso WS channel di chat, con type diverso. Il frontend deve gestirlo.
- Dashboard costi: dati aggregati, non granulari per singolo messaggio. Aggregazione in SQL, non in Python.
- Pre-filtering: documentare il precision/recall del filtro con metriche reali dopo 1 settimana di uso.
