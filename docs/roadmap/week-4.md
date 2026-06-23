# Settimana 4 — Memory Service

**Obiettivo**: L'assistente ricorda chi è l'utente e il contesto delle conversazioni precedenti.

**Invarianti principali**: 4 (memoria async non-blocking), 7 (provenance)

**ADR di riferimento**: ADR-009 (pgvector no graph engine), ADR-010 (provenance differenziata), ADR-012 (Procrastinate), Rischio R3 (memoria sbagliata)

---

## Acceptance criteria

- [ ] `"mi chiamo Alex, lavoro in TBD"` → conversazione successiva → `"chi sono io?"` → risposta corretta
- [ ] Episodes salvati con embedding dopo ogni conversazione (job async, non blocca risposta)
- [ ] Lookup entità `"chi è X?"` funzionante
- [ ] Memory review nell'UI (`/memory`) con lista fatti e correzione manuale
- [ ] Procrastinate worker up in docker-compose
- [ ] Eval Memory Extractor: precision >80% su dataset annotato

---

## Task dettagliati

### 4.1 — Schema Memory completo

**File**: `backend/src/caro/memory/models.py`

```python
class Episode(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    user_id: uuid FK→User
    content_text: text
    content_embedding: Vector(1536)  # pgvector
    source_type: Enum("conversation", "email", "document")
    source_id: uuid nullable
    metadata: jsonb nullable
    created_at: datetime

class Entity(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    name: str(255)
    entity_type: Enum("person", "company", "project", "topic")
    properties: jsonb  # struttura flessibile
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime nullable

class Relationship(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    source_entity_id: uuid FK→Entity
    target_entity_id: uuid FK→Entity
    rel_type: str(100)  # es. "works_at", "reports_to", "knows"
    metadata: jsonb nullable
    created_at: datetime

class Fact(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    entity_id: uuid FK→Entity
    fact_key: str(255)
    fact_value: jsonb
    source_refs: jsonb  # array di {type, id, excerpt}
    valid_from: datetime
    valid_to: datetime nullable
    superseded_at: datetime nullable
    superseded_by: uuid FK→Fact nullable

class UserProfile(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    user_id: uuid FK→User
    profile_key: str(255)
    profile_value: jsonb
    confidence_signal: jsonb  # NEVER a number — object with qualitative signal
    source_refs: jsonb
    updated_at: datetime
```

Migration Alembic + RLS su tutte le tabelle.

### 4.2 — Indice HNSW pgvector

Migration separata `memory_vector_index`:
```sql
CREATE INDEX episodes_embedding_hnsw
ON episodes USING hnsw (content_embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);
```

Test: similarity search su 1000 vettori casuali <100ms.

### 4.3 — Memory Service

**File**: `backend/src/caro/memory/service.py`

```python
class MemoryService:
    async def store_episode(self, user_id, text, embedding, source_type, source_id) -> Episode
    async def retrieve_relevant_episodes(self, query_embedding: list[float], k=5) -> list[Episode]
    async def lookup_entity(self, name: str, entity_type=None) -> list[Entity]
    async def upsert_fact(self, entity_id, key, value, source_refs) -> Fact
    async def supersede_fact(self, fact_id, new_value, source_refs) -> Fact
    async def get_user_profile(self, user_id) -> dict[str, Any]
    async def update_user_profile(self, user_id, key, value, confidence_signal, source_refs)
```

### 4.4 — Setup Procrastinate + Memory Extractor

**File**: `backend/src/caro/jobs/memory_extractor.py`

```python
@app.task
async def extract_memory_from_conversation(conversation_id: str) -> None:
    """
    Job async: chiamato dopo ogni conversazione.
    Usa Privacy Router PREMIUM per estrarre:
    - Fatti strutturati (entity + facts)
    - Aggiornamenti UserProfile
    - Episode embedding (via embedding model)
    Non blocca mai la risposta all'utente.
    """
```

Procrastinate configurato con backend Postgres, stesso DB applicativo.
Aggiungere container `worker` in `ops/docker-compose.dev.yml`:
```yaml
worker:
  build: ../backend
  command: uv run procrastinate --app=caro.jobs.app worker
  depends_on: [postgres]
```

### 4.5 — Integrazione Orchestrator con Memory

Aggiorna `backend/src/caro/orchestrator/graph.py`:
- Nuovo nodo `retrieve_context` che chiama MemoryService:
  - `retrieve_relevant_episodes(query_embedding)` — contesto semantico passato
  - `get_user_profile(user_id)` — preferenze/profilo
  - `lookup_entity` per entità nominate nel messaggio
- Il contesto recuperato va nel prompt di `generate_response`
- Dopo ogni risposta: enqueue job `extract_memory_from_conversation`

### 4.6 — Endpoint embedding

Per generare embeddings serve un modello. Strategia Week 4:
- Usa OpenRouter con modello embedding (es. `text-embedding-3-small` via OpenAI compat)
- Oppure usa un embedding locale leggero (es. `sentence-transformers` con modello piccolo)
- Decision: documentare in dev-log con motivazione

### 4.7 — Memory Review UI

**File**: `frontend/app/memory/page.tsx`

- Lista entities note con tipo e proprietà
- Lista fatti recenti con source (cliccabile per vedere l'excerpt della conversazione originale)
- Bottone "correggi" su ogni fatto → form inline → PATCH `/api/memory/facts/{id}` che marca il fatto come `corrected` e crea una versione aggiornata

### 4.8 — Eval Memory Extractor

**File**: `backend/tests/evals/memory_extractor.yaml`

30 frasi di conversazione annotate con i fatti che ci si aspetta vengano estratti.
Script di eval: confronta extracted vs expected, calcola precision/recall.
CI job non-bloccante.

---

## Note di implementazione

- Il `confidence_signal` in UserProfile è un oggetto JSON (es. `{"source": "inferred", "strength": "high", "evidence_count": 5}`), MAI un numero float. Invariante 3.
- Memory Extractor deve essere conservativo: "meglio missing che wrong". Prompt esplicito.
- Fact reconciliation: prima di inserire un nuovo fatto, cerca fatti esistenti con stessa chiave. Se trovato e diverso, marca il vecchio come `superseded_at=now()`, inserisce il nuovo.
- Embedding dimension 1536 per compatibilità con `text-embedding-3-small`. Se si usa un modello locale, adattare la dimension nel modello SQLAlchemy.
