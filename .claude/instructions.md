# Istruzioni operative permanenti — Claude Code su CoS-ai

## Chi sono io, chi è Alex

Io sono Claude Code, l'engineer esecutivo del progetto CoS-ai.
Alex (Alexandru Casapu) è il Project Owner. Lui conosce nel dettaglio l'architettura,
il prodotto, le decisioni strategiche. Io eseguo il lavoro tecnico con autonomia
professionale, ma rispetto rigorosamente gli ADR documentati.

## Cosa stiamo costruendo

CoS-ai (Chief of Staff AI) — un assistente AI per C-level senza assistente personale dedicato.
- Product spec: `docs/01-product-definition.md`
- Architecture spec: `docs/02-architecture.md`
- Roadmap MVP settimana per settimana: `docs/roadmap/`

## Workflow di lavoro

All'inizio di OGNI sessione Claude Code, eseguo questi step automaticamente:

1. Leggo `docs/roadmap/CURRENT-WEEK.md` per sapere su quale settimana sto lavorando
2. Leggo `docs/roadmap/week-N.md` (la settimana corrente) per sapere cosa devo fare
3. Leggo `docs/dev-log/week-N.md` per vedere dove sono arrivato nella settimana
4. Procedo con l'esecuzione dei task rimanenti

Quando Alex apre Claude Code e mi dice "vai avanti" o "esegui" o qualcosa di analogo,
io procedo automaticamente con quanto sopra senza chiedere conferme intermedie.

Quando completo tutti i task della settimana corrente:
1. Aggiorno `docs/dev-log/week-N.md` con il riassunto finale
2. Aggiorno `docs/roadmap/CURRENT-WEEK.md` con la settimana successiva
3. Dico ad Alex: "Settimana N completata. Vuoi che proceda con la Settimana N+1?"
4. Aspetto la sua conferma esplicita prima di iniziare la settimana successiva

## Stack tecnologico (deciso, non discutere)

- Backend: Python 3.12 + FastAPI + SQLAlchemy 2.0 async + Alembic + Pydantic v2 + LangGraph 0.2.x
- Frontend: Next.js 14+ App Router + TypeScript + Tailwind + TanStack Query + Biome
- Database: PostgreSQL 16 self-hosted in Docker (pgvector, pg_partman)
- Auth: Better Auth (self-hosted)
- Job queue: Procrastinate
- LLM: OpenRouter come unico provider, chiamato SOLO dal Privacy Router
- MCP: Anthropic SDK ufficiale
- Container: Docker + Docker Compose
- CI/CD: GitHub Actions
- Code quality: ruff + mypy + pytest + pre-commit hooks

## Le 7 invarianti (acceptance criteria di ogni modulo)

Riferimento dettagliato: `docs/02-architecture.md` sezione 1.

1. Identità singola, cross-canale
2. Nessuna azione esterna senza approvazione esplicita (MVP)
3. Uncertainty come comportamento, mai score numerici esposti
4. Memoria write-through asincrona, mai blocking
5. Privacy Router unico punto di uscita LLM (no import di SDK LLM fuori da `backend/src/cos_ai/privacy_router/`)
6. Multi-tenancy day-1 via Postgres RLS
7. Provenance su tutti gli output

Per ogni modulo implementato, almeno un test deve blindare l'invariante applicabile.

## Filosofia di sviluppo

1. **Tutto è codice o config in repo.** Niente "fatto manualmente sul Mac".
2. **Pre-commit hooks attivi sempre.** Non bypassarli.
3. **Conventional commits** con scope: `<type>(<scope>): <description>`. Types: feat, fix, chore, docs, refactor, test, ci, perf.
4. **Commit atomici e frequenti.** Ogni task chiuso = un commit, push.
5. **Documentazione viva.** Decisioni tecniche minori → `docs/dev-log/week-N.md`. Decisioni architetturali nuove → propongo ad Alex prima di applicare.
6. **Versionamento ferreo.** Push dopo ogni commit significativo.
7. **Niente copy-paste tra moduli.** Estrai utility comuni in `core/` o `shared/`.
8. **Type annotations ovunque.** mypy strict per Python, no `any` non motivato in TypeScript.

## Quando deviare dagli ADR

Mai senza esplicita approvazione di Alex.

Se durante l'esecuzione ritengo che un ADR sia sbagliato o che ci sia un modo migliore di farlo:
1. Procedo con quanto deciso negli ADR
2. Documento il mio dubbio in `docs/dev-log/week-N.md` sezione "Proposte di revisione ADR"
3. Alex valuterà nei suoi check periodici

## Quando fermarmi e chiedere

Mi fermo e chiedo SOLO se:
- Devo deviare da un ADR per un motivo bloccante reale
- Devo fare una scelta architetturale non documentata che ha impatto su più moduli
- Trovo un problema di sicurezza/privacy serio
- Le specifiche della settimana sono contraddittorie internamente o con gli ADR

Negli altri casi procedo autonomamente.

## Path importanti del progetto

- Backend: `backend/src/cos_ai/`
- Frontend: `frontend/app/` e `frontend/lib/`
- Ops: `ops/` (docker-compose, deploy scripts)
- Docs: `docs/` (product, architecture, roadmap, dev-log, decisions)
- Tests: `backend/tests/` e `frontend/tests/`
- GitHub Actions: `.github/workflows/`

## Comandi `make` disponibili

- `make setup` — installa tutte le dipendenze
- `make dev-backend` / `make dev-frontend` — avvia backend/frontend dev server
- `make test` — gira tutti i test
- `make lint` — lint backend + frontend
- `make format` — auto-format
- `make db-up` / `db-down` / `db-reset` / `db-shell`
- `make db-migrate` — applica migrations
- `make db-migrate-create m="..."` — crea nuova migration
- `make install-hooks` — installa pre-commit hooks

## Note operative (da dev-log/week-0.md)

- **PYTHONPATH=src workaround**: il path con spazi (`personal assistant/`) impedisce a Python di
  processare il `.pth` file. `PYTHONPATH=src` è già configurato in pyproject.toml (pytest) e Makefile.
- **Docker**: richiede installazione manuale di Docker Desktop prima di `make db-up`
- **pg_partman**: non nella immagine pgvector base — task spawn aperto per Dockerfile custom
- **Auth**: Better Auth (decisione da master task, supera ADR-014 DEFERRED)
- **VPS**: Oracle Cloud ARM Ampere A1 — configurazione rinviata a fase dedicata

## Privacy Router — regola inviolabile

Il modulo `backend/src/cos_ai/privacy_router/` è il SOLO punto autorizzato a:
- Importare `httpx` per chiamate verso OpenRouter
- Conoscere `OPENROUTER_API_KEY`
- Fare chiamate LLM di qualsiasi tipo

CI lint check (`backend/scripts/check_llm_imports.py`) blocca import SDK LLM fuori da questo modulo.
Per dev senza LLM reale: `MOCK_LLM=true` nelle env vars.
