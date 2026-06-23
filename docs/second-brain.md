# Second Brain — Vault Feature Design

> **Stato**: Fase 1 implementata (giugno 2026)
> **Data**: giugno 2026
> **Riferimento architettura**: `02-architecture.md`
> **ADR correlati**: ADR-009 (pgvector), ADR-021 (ReAct loop), ADR-006 (RLS)

> **Implementazione Fase 1** — file principali:
> - Migration: `backend/migrations/versions/n0o1p2q3r4s5_second_brain_vault.py`
> - Modelli: `backend/src/caro/vault/models.py`
> - Service: `backend/src/caro/vault/service.py`
> - API: `backend/src/caro/vault/router.py` (`/api/vault/*`)
> - Job embed: `backend/src/caro/jobs/embed_note.py`
> - Context injection: `memory/service.py` (`format_memory_context` + `format_notes_for_context` + `smart_truncate_markdown`), wired in `orchestrator/graph.py`
> - Tool AI: `note_create` / `note_append` / `note_update` in `orchestrator/tools.py`
> - Frontend: `frontend/app/vault/page.tsx`

---

## Obiettivo

Aggiungere a Caro un sistema di note personali tipo Obsidian, integrato con la memoria esistente. L'utente può creare note markdown, collegarle con `[[wikilinks]]`, navigare il grafo delle connessioni, e l'AI legge/scrive queste note come parte del suo contesto.

---

## Cos'è — in una frase

Un vault di note strutturate, linked tra loro, che l'AI usa come memoria esplicita controllata dall'utente.

---

## Perché non basta il sistema di memoria attuale

Il sistema attuale (`Episode`, `Entity`, `Fact`, `UserPreference`) è **passivo e automatico**: la memoria viene estratta da conversazioni in background, senza controllo diretto dell'utente. Il Second Brain aggiunge la dimensione **attiva ed esplicita**: l'utente scrive ciò che vuole che l'AI sappia, e può strutturarlo come preferisce.

| | Memoria attuale | Second Brain (nuovo) |
|--|-----------------|----------------------|
| Origine | estratta automaticamente da conversazioni | scritta esplicitamente dall'utente |
| Struttura | episodi piatti + fatti su entità | note markdown con link bidirezionali |
| Controllo | indiretto (correzione a posteriori) | diretto (l'utente decide cosa c'è) |
| Navigazione | lista / ricerca | grafo visuale |
| AI integration | contesto iniettato | tool + contesto iniettato |

---

## Architettura

### Posizionamento nel sistema esistente

```
[Second Brain — Vault]
        │
        ├── note scritte dall'utente ──────────────► Note table (nuovo)
        │                                               │
        ├── [[wikilinks]] tra note ──────────────────► NoteLink table (nuovo)
        │                                               │
        └── AI estrae note da conversazioni ─────────► stesso Note table
                                                        │
                                                        ▼
                                              embed ──► Episode table (esistente)
                                                        │
                                                        ▼
                                              MemoryService.retrieve_relevant_episodes()
                                                        │
                                                        ▼
                                              format_memory_context() ──► system prompt
```

Le note vengono embeddate e indicizzate come `Episode` con `source_type="note"`, così rientrano automaticamente nel context injection esistente senza modificare l'orchestratore.

---

## Modello dati

### Tabella `notes`

```sql
CREATE TABLE notes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title           TEXT NOT NULL,           -- sempre salvato lowercase (normalizzazione app layer)
    content         TEXT NOT NULL            -- markdown, max 20.000 chars (enforced in API)
                    CONSTRAINT notes_content_length CHECK (length(content) <= 20000),
    tags            JSONB NOT NULL DEFAULT '[]'
                    CONSTRAINT notes_tags_limit CHECK (jsonb_array_length(tags) < 50),
    source_type     TEXT NOT NULL DEFAULT 'manual',  -- 'manual' | 'ai_extracted'
    archived        BOOLEAN NOT NULL DEFAULT false,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Unicità titolo per utente (note attive), case-insensitive via normalizzazione lowercase.
-- Necessario per parsing [[wikilinks]] deterministico.
-- Stessa filosofia Obsidian: un vault, un nome per nota.
CREATE UNIQUE INDEX uq_notes_user_title_active
    ON notes (tenant_id, user_id, title)
    WHERE archived = false;

-- RLS (stessa pattern di tutte le tabelle multi-tenant)
ALTER TABLE notes ENABLE ROW LEVEL SECURITY;
```

**`source_type`**:
- `manual` — scritta dall'utente direttamente, o tramite tool `note_create/update/append` su comando esplicito dell'utente
- `ai_extracted` — creata autonomamente dall'AI (futuro memory_extractor) senza comando esplicito

La distinzione è: se c'è un intent esplicito dell'utente → `manual`. Se l'AI agisce in autonomia → `ai_extracted`.

**Invariante scritture atomiche**: tutte le scritture su `notes.content` sono atomiche a livello DB. `note_append` usa SQL concatenation (`content || :text`), non read-modify-write applicativo. Questo elimina la race condition tra editor frontend e tool AI che scrivono sulla stessa nota simultaneamente.

### Tabella `note_links`

```sql
CREATE TABLE note_links (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source_note_id  UUID NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    target_note_id  UUID REFERENCES notes(id) ON DELETE SET NULL,  -- NULL = dangling link
    link_text       TEXT NOT NULL,   -- testo dentro [[...]]
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

I link vengono ricalcolati ogni volta che una nota viene salvata: parsing `[[...]]` → normalizzazione lowercase del `link_text` → match su `title` (anch'esso lowercase) → upsert `note_links`. Link a note inesistenti restano come `target_note_id = NULL` (dangling) — l'UI li mostra come link non risolti.

**Link parsing sincrono in Fase 1**: il ricalcolo avviene in transazione con il salvataggio. Per vault piccoli (<100 note per utente) è accettabile. Da monitorare su note con molti `[[link]]` — se diventa un collo di bottiglia, spostare in job asincrono in Fase 2.

**UX per dangling link**: click su un `[[link]]` non risolto (evidenziato in UI con colore diverso) → crea automaticamente una nuova nota con quel titolo (comportamento Obsidian). Non mostra errore. Questo flusso deve essere gestito dall'editor frontend: intercetta il click sul link dangling e apre un modal "Crea nota '...'?" oppure naviga direttamente al create con titolo pre-compilato.

**Case-insensitive**: titoli e `link_text` sono sempre normalizzati lowercase in application layer prima di salvare/parsare. `[[Fornitori]]` e `[[fornitori]]` puntano alla stessa nota. Nessuna estensione CITEXT necessaria.

**Re-resolving dei dangling link (Fase 1)**: quando una nota viene creata o rinominata, il `NoteService` esegue in transazione una query mirata per risolvere i link pendenti:

```sql
UPDATE note_links
SET target_note_id = :new_note_id
WHERE link_text = :title           -- title già lowercase
  AND target_note_id IS NULL
  AND tenant_id = :tenant_id
  AND (SELECT archived FROM notes WHERE id = :new_note_id) = false
```

Il guard `archived = false` impedisce che una nota archiviata con lo stesso titolo (lecita grazie al partial unique index) intercetti i link destinati alla nuova nota attiva. La query è economica grazie all'indice `ix_note_links_link_text` (vedi Migration).

**Gestione rinomina**: quando una nota cambia titolo da A → B, `target_note_id` mantiene la connessione corretta nel grafo (il link non è rotto logicamente), ma il `link_text` nelle note collegate resta "a" (lowercase). Per la Fase 1 l'UI mostra un badge "link obsoleto" sulle frecce dove `link_text ≠ note.title`. Il refactoring automatico del testo delle altre note è rimandato alla Fase 2.

### Episode bridge

Quando una nota viene creata o aggiornata, viene schedulato un job Procrastinate `embed_note` (coda `memory`) che:
1. Chiama `set_tenant_context(db, tenant_id)` — **obbligatorio prima di qualsiasi query**, esattamente come `memory_extractor.py`. Il job riceve `tenant_id` come parametro esplicito; senza questo, RLS blocca tutte le query.
2. Chiama `PrivacyRouter.embed(note.title + "\n\n" + note.content)` — contenuto intero, senza truncation arbitraria. `text-embedding-3-small` supporta ~8191 token (~32K chars): il hard limit di 20K chars sulla nota corrisponde a ~5K token, abbondantemente sotto soglia.
3. Fa upsert in `Episode` con `source_type="note"`, `source_id=note.id`, `importance_score=0.9`

**importance_score fisso a 0.9**: le note sono verità esplicita scritta dall'utente — devono vincere sugli episodi conversazionali (default `0.5`) a parità di rilevanza semantica. Il valore `0.9` è fisso per tutte le note in Fase 1. **Assunzione forte**: tratta bozze e appunti grezzi con lo stesso peso di note rifinite. In Fase 2 aggiungere campo `status` (`draft | final`) che abbassa il peso delle bozze (es. `0.6`) senza modificare l'architettura.

**Embedding e diluzione semantica**: embeddare una nota che parla di 3 argomenti diversi produce un vettore "medio" che potrebbe non rappresentare bene nessuno dei tre. Per Fase 1 è accettabile (note tendenzialmente atomiche per il limite 20K + filosofia Obsidian). Il chunking per note multi-topic è Fase 3.

**Race condition (Fase 1)**: se l'utente salva la stessa nota 3 volte in rapida successione vengono schedulati 3 job. L'ordine di esecuzione non è garantito. Fix: il job riceve `note_updated_at` come parametro e fa l'upsert su `Episode` solo se il timestamp è più recente di quello già registrato:

```python
@procrastinate_app.task(queue="memory")
async def embed_note(note_id: str, note_updated_at: str) -> None:
    # Fetch note
    # Se episode esiste e episode.metadata_["note_updated_at"] >= note_updated_at: skip
    # Altrimenti: embed + upsert con metadata_ = {"note_updated_at": note_updated_at}
```

Questo rende il job idempotente e immune a esecuzioni fuori ordine.

Questo consente alla ricerca semantica esistente di trovare contenuti del vault senza modifiche all'orchestratore.

---

## API

Tutti gli endpoint sotto `/api/vault/`. Auth: stesso bearer token del resto del sistema. RLS garantisce isolamento tenant.

### Note CRUD

```
POST   /api/vault/notes
       body: { title, content, tags? }
       → 422 se len(content) > 20.000 chars
         Tradeoff deliberato Fase 1: previene saturazione context window e embedding dilution.
         Utenti con documenti lunghi devono frammentare in note più piccole (coerente con filosofia
         Obsidian di atomicità). Il limite verrà alzato in Fase 2 contestualmente al chunking.
       → Note + link estratti + job embed schedulato

GET    /api/vault/notes
       query: ?tag=X&q=testo&archived=false
       → Note[] (senza content per performance, solo title+tags+updated_at)

GET    /api/vault/notes/{id}
       → Note + backlinks[] + outgoing_links[]

PATCH  /api/vault/notes/{id}
       body: { title?, content?, tags?, archived? }
       → 422 se len(content) > 20.000 chars
       → Note aggiornata + link ricalcolati + embed rischedulato

DELETE /api/vault/notes/{id}
       → soft delete (archived=true) non hard delete, per non rompere backlinks
```

### Graph

```
GET    /api/vault/graph
       → { nodes: [{id, title, tags}], edges: [{source, target, link_text}] }
       Usato dal frontend per renderizzare il grafo D3.
       Esclude note archiviate.
```

### Search

```
GET    /api/vault/search?q=query
       → Note[] rankate per rilevanza (full-text pg tsvector + semantic via pgvector)
```

### Autocomplete wikilink

```
GET    /api/vault/notes/autocomplete?q=prefisso&limit=10
       → [{id, title}]  — solo titoli, risposta <100ms
       Usato dal frontend per il dropdown [[...]] durante la digitazione.
       Query: ILIKE su title con indice (o full-text 'simple').
       Esclude note archiviate.
```

---

## Frontend

### Nuove pagine

| Route | Componente | Descrizione |
|-------|-----------|-------------|
| `/vault` | `VaultPage` | Sidebar note + editor markdown |
| `/vault/graph` | `GraphPage` | Grafo D3 interattivo |
| `/vault/[id]` | `NotePage` | Vista singola: content + backlinks panel |

### `/vault` — layout principale

```
┌─────────────────────────────────────────────────────────┐
│  [+ Nuova nota]   [🔍 cerca]              [Grafo ↗]     │
├──────────────┬──────────────────────────────────────────┤
│              │                                          │
│  Sidebar     │   Editor markdown                        │
│  ─────────   │   ──────────────                         │
│  #tag1       │   # Titolo nota                          │
│  #tag2       │                                          │
│              │   Contenuto... [[link ad altra nota]]    │
│  Note:       │                                          │
│  > Nota A    │   ─────────────────────────────          │
│    Nota B    │   Backlinks (chi linka questa nota)      │
│    Nota C    │   ← Nota B — "...excerpt..."             │
│              │   ← Nota D — "...excerpt..."             │
└──────────────┴──────────────────────────────────────────┘
```

**`[[wikilink]]` autocomplete**: mentre si digita `[[`, dropdown con note esistenti filtrate per titolo tramite `GET /api/vault/notes/autocomplete?q=...`. Target <100ms. Al click inserisce `[[Titolo Nota]]`.

### `/vault/graph` — grafo

- Libreria: `@react-sigma/core` (lightweight, WebGL-based, buona per grafi medi)
- Nodi colorati per tag principale
- Click su nodo → apre `/vault/[id]`
- Hover → mostra titolo + excerpt
- Note isolate (0 link) visibili ma in grigio

---

## AI Integration

### Tool `note_create`

Nuovo tool nel `ToolExecutor` (tipo `WRITE_LOCAL`, non richiede approval gate):

```python
"note_create": {
    "description": "Crea una nota nel vault dell'utente",
    "parameters": {
        "title": str,
        "content": str,   # markdown
        "tags": list[str]  # opzionale
    }
}
```

L'AI lo usa quando l'utente dice cose come:
- "ricordati che il mio fornitore preferito è X"
- "prendi nota: riunione con Marco ogni giovedì"
- "salva questo nel vault"

### Tool `note_update` e `note_append` (Fase 1, non 3)

Senza questi tool l'AI è menomata su casi d'uso ovvi. Se l'utente dice "aggiungi il fornitore Y alla nota sui fornitori", senza `note_update` l'AI creerebbe un duplicato o fallirebbe sul vincolo di unicità del titolo.

```python
"note_update": {
    "description": "Sovrascrive il contenuto di una nota esistente nel vault",
    "parameters": {
        "note_id": str,   # UUID della nota
        "title": str,     # opzionale — rinomina la nota
        "content": str,   # nuovo contenuto completo
        "tags": list[str] # opzionale
    }
}

"note_append": {
    "description": "Aggiunge contenuto in fondo a una nota esistente senza sovrascriverla",
    "parameters": {
        "note_id": str,
        "content": str    # markdown da appendere
    }
}
```

`note_append` è preferibile a `note_update` per l'AI nei casi di aggiunta: è più sicura (non può cancellare contenuto esistente per errore). L'AI deve usare `note_append` per default e `note_update` solo quando l'utente chiede esplicitamente di riscrivere.

**Atomicità di note_append**: l'operazione usa SQL concatenation atomica, non read-modify-write:

```sql
UPDATE notes SET content = content || :append_text, updated_at = now()
WHERE id = :note_id AND tenant_id = :tenant_id
```

Questo elimina la race condition tra editor frontend e tool AI che scrivono sulla stessa nota simultaneamente.

**Micro-header enforced a backend** (non nel prompt del tool): `NoteService.append()` inserisce automaticamente l'header temporale prima del contenuto aggiunto:

```python
def _build_append_text(content: str) -> str:
    today = datetime.date.today().strftime("%d/%m/%Y")
    return f"\n\n### Aggiornamento del {today}\n\n{content}"
```

Enforcement backend è robusto rispetto al prompt drift dell'LLM nel tempo. Il `description` del tool non contiene istruzioni sul formato.

### Context injection

Le note embeddano in `Episode` con `source_type="note"` — `retrieve_relevant_episodes()` le restituisce nel pool di recupero semantico.

**Importante**: note ed episodi conversazionali hanno peso epistemico diverso per l'LLM. Una nota è verità esplicita scritta dall'utente; un episodio è un'osservazione estratta dall'AI. Mischiarli nello stesso blocco testo è semanticamente sbagliato.

`format_memory_context()` va modificato in **Fase 1** per separare i due tipi:

```python
# Episodi da source_type != "note" → "### Past conversation excerpts"
# Episodi da source_type == "note" → "### Note vault (scritte dall'utente)"
```

Il blocco Note vault precede gli episodi conversazionali nel prompt e porta l'istruzione esplicita:
```
### Note vault (scritte dall'utente)
Queste sono note esplicite che l'utente ha scritto nel suo Second Brain.
Trattale come verità diretta, non come osservazioni inferite.
Se una nota sembra contraddire informazioni più recenti emerse nella conversazione,
chiedi chiarimenti all'utente invece di assumere ciecamente il contenuto della nota.
```

**Token budget separato (Fase 1)**: la sezione Note vault ha un proprio budget configurabile indipendente da quello degli episodi (default 1500 token, configurabile via settings). Da monitorare in produzione: se gli utenti hanno vault densi il limite sarà raggiunto frequentemente — in quel caso aumentare o migliorare il retrieval (recuperare paragrafi rilevanti invece di note intere). `format_memory_context()` già usa `format_episodes_for_context()` con budget per gli episodi conversazionali — lo stesso meccanismo va applicato alle note. Se le note rilevanti superano il budget, vengono troncate tramite `smart_truncate_markdown(text, max_tokens)` che tronca a boundary di paragrafo (`\n\n`) o header (`#`), mai a carattere fisso. Troncare a metà un codeblock o un `[[link` inietta markdown rotto nel system prompt e degrada la qualità dell'LLM.

```python
def smart_truncate_markdown(text: str, max_tokens: int, chars_per_token: int = 4) -> str:
    max_chars = max_tokens * chars_per_token
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    for sep in ("\n#", "\n\n"):
        last = truncated.rfind(sep)
        if last > max_chars // 2:
            return truncated[:last].rstrip() + "…"
    return truncated.rstrip() + "…"
```

Questo è un cambiamento a `memory/service.py:format_memory_context()` — piccolo ma necessario dal day 1.

### Politiche per note archiviate

- **Backlink da nota archiviata** → mostrato nel panel con badge "archiviata" + pulsante per ripristinarla; non escluso silenziosamente
- **Link uscenti da nota archiviata** → esclusi dal grafo visuale, mantenuti in DB (già garantito dal soft-delete)
- **Grafo** → esclude nodi archiviati ma mantiene le relazioni in DB per coerenza storica

### Memory extractor esteso (fase 2)

`memory_extractor.py` può essere esteso per suggerire note esistenti correlate dopo ogni conversazione — "questa conversazione è correlata alla nota X, vuoi aggiornare il link?". Non bloccante, da fare dopo il MVP vault.

---

## Vincoli di sistema da rispettare

### Invariante 4 — Memoria write-through asincrona
L'embedding della nota non blocca il salvataggio. `POST /api/vault/notes` risponde subito con la nota salvata; il job `embed_note` è schedulato in background su coda `memory`.

### Invariante 5 — Privacy Router unico punto LLM
L'embedding usa `PrivacyRouter.embed()` — nessuna chiamata diretta a OpenAI/Anthropic.

**Limitazione nota**: il contenuto delle note viene embeddato integralmente, inclusi eventuali dati sensibili che l'utente scrive esplicitamente (password, token, dati personali di terzi). Per Fase 1 non c'è content filtering pre-embedding. Da valutare in future versioni se la privacy policy del tenant lo richiede. L'utente è consapevole che ciò che scrive nel vault viene processato dal Privacy Router.

### Invariante 6 — Multi-tenancy RLS
`notes` e `note_links` hanno `tenant_id` + RLS abilitato, stessa pattern di tutte le altre tabelle.

### Invariante 7 — Provenance
Ogni `Episode` generato da nota porta `source_type="note"`, `source_id=note.id` — tracciabile indietro.

---

## Migration

Nuova migration Alembic:

```
backend/migrations/versions/XXXX_second_brain_vault.py
```

Crea:
- `notes` table con RLS policy + CHECK constraints (content length, tags limit)
- `note_links` table con RLS policy
- Index: `ix_notes_user_id`, `ix_notes_tenant_id`, `ix_note_links_source`, `ix_note_links_target`
- **`ix_note_links_link_text`** — necessario per la query di re-resolving dangling link (senza: seq scan ad ogni salvataggio)
- Full-text search index: `to_tsvector('simple', title || ' ' || content)` — `'simple'` invece di `'italian'` per vault multilinguaPersona (no stemming, funziona per qualsiasi lingua)

---

## Piano di implementazione

### Fase 1 — MVP (core funzionante)

1. **Migration Alembic**: `notes` + `note_links`
   - CHECK constraints: `content` ≤ 20K chars, `tags` < 50 elementi
   - Indice unico `(tenant_id, user_id, title) WHERE archived = false`
   - Indice `ix_note_links_link_text` (necessario per re-resolve dangling)
   - Full-text index con `'simple'` (multilinguaPersona)
2. **`NoteService`**:
   - Normalizzazione lowercase su `title` e `link_text` (case-insensitive wikilinks)
   - CRUD + link parsing + upsert `note_links` ad ogni salvataggio
   - Re-resolving dangling in transazione al create/rename, con guard `archived = false`
   - `append()` atomico via SQL concatenation + micro-header temporale enforced a backend
3. **Job `embed_note`** (coda `memory`):
   - `importance_score = 0.9` fisso per tutte le note
   - Parametro `note_updated_at` per idempotenza contro esecuzioni fuori ordine
4. **`format_memory_context()`** in `memory/service.py`:
   - Sezione "### Note vault" separata, con istruzione esplicita per l'LLM
   - Token budget dedicato (1500 token) + `smart_truncate_markdown()` a boundary paragrafo
5. **API `/api/vault/`**: CRUD + graph endpoint + autocomplete endpoint + validazione hard limit 20K chars
6. **Frontend**: sidebar + editor + `[[autocomplete]]` (target <100ms) + backlinks panel + badge "link obsoleto" + flusso "click dangling link → crea nota"
7. **Tool `note_create`, `note_update`, `note_append`**: `source_type = 'manual'` per tutti e tre
8. **Job `embed_note`**: `set_tenant_context()` come prima istruzione (RLS)

**Deliverable**: note create, linkate, viste dall'AI con sezione dedicata e budget controllato; AI crea/aggiorna senza duplicati, race condition o saturazione context window.

### Fase 2 — Graph + search + rename refactor

9. Frontend `/vault/graph` con `@react-sigma/core` (limite 500 nodi, lazy loading, filtro per tag)
10. `GET /api/vault/search` con full-text + semantic ranking
11. Tag filtering nella sidebar
12. Refactoring automatico `link_text` al rename (sostituisce badge "link obsoleto")
13. Campo `status` su note (`draft | final`) che modula `importance_score` (bozze = 0.6, finali = 0.9)
14. Alza limite 20K chars + chunking per note multi-topic

### Fase 3 — AI enhancement

15. Memory extractor suggerisce note correlate dopo conversazione
16. Tool `note_search` per l'AI (ricerca nel vault senza passare da context injection)
17. Retrieval per paragrafo (invece di nota intera) per vault densi con budget ridotto

---

## ADR da creare

**ADR-023** — Second Brain Vault
- Decisione: note separate da Episode (non riuso Episode direttamente)
- Motivazione: lifecycle diverso, UI diversa, l'utente deve poter scrivere liberamente senza che ogni nota diventi un "episodio conversazionale"
- Bridge via embed → Episode è l'integrazione, non la rappresentazione
- Alternativa scartata: riusare Episode con `source_type="note"` come unica tabella — accoppiamento troppo forte, impossibile mostrare backlinks, niente titolo strutturato

---

## Dipendenze esterne

| Libreria | Dove | Motivo |
|----------|------|--------|
| `@react-sigma/core` | frontend | grafo WebGL (alternativa: `react-force-graph`, più semplice ma canvas) |
| nessuna nuova | backend | tutto usa Postgres/pgvector già presente |

---

*Da approvare. Nessuna modifica al codebase finora.*
