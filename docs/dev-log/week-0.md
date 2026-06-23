# Dev Log — Week 0: Foundation Setup

**Date**: 2026-05-24
**Engineer**: Claude Sonnet 4.6 (executing) + Alex Casapu (product owner)

---

## Task completati

| Task | Descrizione | Status |
|------|-------------|--------|
| 0.1 | Repository scaffolding (README, .gitignore, LICENSE, .editorconfig, Makefile) | ✅ |
| 0.2 | Backend scaffold (FastAPI + uv, struttura moduli, health endpoint, test) | ✅ |
| 0.3 | Frontend scaffold (Next.js 14, Tailwind v4, Biome, TanStack Query) | ✅ |
| 0.4 | Postgres locale via Docker Compose (pgvector:pg16) | ✅ (file creati; Docker non installato, vedere note) |
| 0.5 | Pre-commit hooks + GitHub Actions CI | ✅ |
| 0.6 | Alembic async migrations | ✅ |
| 0.7 | Dev log + aggiornamento Claude instructions | ✅ |
| 0.8 | Verifica finale end-to-end | In progress |

---

## Decisioni tecniche prese in autonomia

### 1. `pythonpath = ["src"]` in pytest config
**Problema**: uv installa il pacchetto come editable via `.pth` file, ma il file `.pth`
non viene processato correttamente da Python quando il path della working directory
contiene spazi (`/Users/casapu/Documents/project/personal assistant/`).
**Decisione**: aggiunto `pythonpath = ["src"]` a `[tool.pytest.ini_options]` in `pyproject.toml`.
Questa è la modalità raccomandata dalla documentazione pytest per i progetti con `src`-layout.
**Impatto**: nessuno. È la soluzione canonica.

### 2. `PYTHONPATH=src` nel target `dev-backend` del Makefile
**Motivazione**: stesso problema del punto 1. Uvicorn non trova il modulo `caro` senza
che `src` sia in sys.path.
**Nota per il futuro**: se si sposta il progetto in una directory senza spazi questo
workaround può essere rimosso, ma non è necessario farlo.

### 3. Biome invece di Prettier
**Motivazione**: Biome è lo strumento più veloce e moderno per lint+format TypeScript/JavaScript
in un unico tool. Minore configurazione, minore surface di manutenzione. La community
Next.js si sta orientando verso Biome.
**Trade-off**: Biome non supporta ancora pienamente il CSS con sintassi Tailwind v4 (`@theme`).
Soluzione: CSS escluso dal controllo Biome (`"!**/*.css"` negli includes).

### 4. Biome version 2.4.15 (installata automaticamente da create-next-app)
**Nota**: il `$schema` in `biome.json` è stato aggiornato alla versione effettivamente installata.
Il default che avevo scritto (`2.0.0`) causava warning. Usato sempre `2.4.15`.

### 5. `pg_partman` non inclusa nell'immagine `pgvector/pgvector:pg16`
**Verifica**: l'immagine Docker ufficiale `pgvector/pgvector:pg16` NON include `pg_partman`.
`pg_partman` è disponibile in PostgreSQL via `CREATE EXTENSION` solo se il pacchetto OS
è installato (`postgresql-16-partman` su Debian/Ubuntu).
**Decisione**: `init-db.sql` crea solo `vector`. La riga `pg_partman` è commentata
con nota esplicativa. Per la produzione, creare un `Dockerfile` custom che estende
l'immagine pgvector e installa il pacchetto OS.

### 6. detect-secrets e false positivi
- `backend/src/caro/config.py:jwt_secret` — il default `CHANGE_ME_IN_PRODUCTION` viene
  flaggato. È nella `.secrets.baseline` come falso positivo riconosciuto.
- `backend/migrations/versions/90b10234907c_initial_empty.py:revision` — l'ID di revisione
  Alembic (hex string) viene flaggato. Aggiunto `# pragma: allowlist secret` inline.
- `.github/workflows/ci.yml` — credenziali test hard-coded. Aggiunto `# pragma: allowlist secret`.

### 7. GitHub Actions: Alembic non viene testato in CI senza DB
In CI, pytest gira senza un DB Postgres. Le migrazioni non vengono eseguite in CI
nella pipeline attuale. Questo è accettabile per la Settimana 0 — nella Settimana 1,
quando avremo le prime migrazioni reali, aggiungeremo un job CI con servizio Postgres.

### 8. Next.js versione
create-next-app ha installato Next.js 16.2.6 (non 14 come indicato nel task).
Questo è più recente del minimo richiesto — compatibile con App Router. Ho mantenuto.
Il CLAUDE.md generato da create-next-app avvisa di breaking changes — da tenere presente.

---

## Note importanti: Docker non installato

**Stato**: Docker Desktop non è presente sulla macchina.
`docker` e `docker compose` non sono nel PATH.

**Impatto Task 0.4**: i file Docker Compose sono stati creati correttamente
(`ops/docker-compose.dev.yml`, `ops/init-db.sql`, `ops/.env.dev.example`),
ma non è possibile verificare il funzionamento.

**Impatto Task 0.8**: la verifica end-to-end del backend richiede Postgres.
Senza Docker, non è possibile avviare il DB locale. I test di health che non
toccano il DB funzionano comunque.

**Azione richiesta ad Alex**:
1. Installare Docker Desktop da https://docker.com/products/docker-desktop
2. Dopo l'installazione, eseguire:
   ```bash
   cp ops/.env.dev.example ops/.env.dev
   make db-up
   make db-migrate
   ```
3. Verificare con: `make db-shell` → `SELECT * FROM pg_extension WHERE extname = 'vector';`

---

## Domande aperte per Alex

### Q1: ADR-011 (Hetzner) vs master task (Oracle Cloud)
Il documento `02-architecture.md` (ADR-011) specifica **Hetzner Cloud** come VPS di produzione.
Il master task indica **Oracle Cloud ARM Ampere A1**.
**Assunzione corrente**: Oracle Cloud per la VPS fase 0, coerente con il master task.
ADR-011 sarà aggiornato quando si riattiverà la VPS.

### Q2: ADR-014 (Auth DEFERRED) vs Better Auth già menzionato
`02-architecture.md` ADR-014 dice che la decisione sull'auth è DEFERRED post-consulenza security.
Tuttavia, `instructions.md` e il master task menzionano esplicitamente **Better Auth**.
**Assunzione corrente**: Better Auth è la scelta (come indicato nel master task).
Le directory `frontend/` e `backend/auth/` sono placeholder — implementazione nella Settimana 1+.
**Nota**: Better Auth gira nel frontend Next.js per il client, con accesso diretto al DB.
Il backend manterrà JWT validation per proteggere gli endpoint API.

### Q3: VPS da riattivare
Il task menziona "Oracle Cloud ARM Ampere A1 — al momento spento, lo riattiveremo in Settimana 0-fase-VPS".
Questo step è fuori scope della presente sessione — quando sarà il momento, serve:
- IP della VPS
- SSH key per l'accesso
- Decision su dominio/DNS Cloudflare

---

## Per la Settimana 1 — cosa è pronto

### Pronto
- ✅ Backend FastAPI avviabile localmente con `make dev-backend`
- ✅ Frontend Next.js avviabile con `make dev-frontend`
- ✅ Struttura moduli backend (tutti i componenti architetturali hanno la loro directory)
- ✅ Config Pydantic per env vars
- ✅ SQLAlchemy async engine + session factory (pronti per i modelli)
- ✅ Alembic configurato — primo `make db-migrate-create m="..."` creerà le tabelle reali
- ✅ Pre-commit hooks attivi — ogni commit è validato
- ✅ CI pipeline su GitHub Actions (da attivare dopo il push)

### Settimana 1 — prossimi passi tecnici
1. **Docker Desktop** — richiede azione Alex (installazione)
2. **Auth** — scegliere e implementare Better Auth nel frontend + JWT validation nel backend
3. **Primo schema DB** — modelli SQLAlchemy per Identity, Conversation, iniziali
4. **Privacy Router** — implementare il modulo di chiamata LLM via OpenRouter
5. **Channel Gateway** — WebSocket/SSE per comunicazione frontend↔backend in real-time
6. **ADR-011 update** — documentare la scelta Oracle Cloud vs Hetzner

---

## Note operative

- Il `lib/api-client.ts` nel frontend è un placeholder minimale. Crescerà nella Settimana 1
  quando avremo endpoint reali da consumare.
- Le directory dei moduli backend (`auth/`, `conversation/`, etc.) contengono solo `__init__.py`.
  Ogni modulo sarà implementato partendo dalle acceptance criteria basate sulle invarianti.
- Il `.gitignore` esclude correttamente `.env`, `.env.*`, ma include `.env.*.example`.
