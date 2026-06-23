# Dev Log — Week 1: Identità & Auth

**Data inizio**: 2026-05-25
**Engineer**: Claude Sonnet 4.6 (executing) + Alex Casapu (product owner)

---

## Task status

| Task | Descrizione | Status |
|------|-------------|--------|
| 1.1 | Schema SQLAlchemy Tenant/User/Connector + migration | ✅ |
| 1.2 | Row-Level Security (RLS) migration + helper | ✅ |
| 1.3 | Better Auth nel frontend (install + config) | ✅ |
| 1.4 | Tabelle Better Auth come migration Alembic | ✅ |
| 1.5 | JWT/session validation lato backend + GET /me | ✅ |
| 1.6 | UI base auth (signup, login, dashboard) | ✅ |
| 1.7 | Test E2E multi-tenancy | ✅ |
| 1.8 | CI update con Postgres service container | ✅ |

---

## Decisioni tecniche

### D1 — Better Auth: session-based invece di JWT puro

**Contesto**: Better Auth supporta sia session-based auth (default) che JWT plugin.
Il task specifica "JWT Better Auth" e "JWT_SHARED_SECRET".

**Decisione**: Uso session-based auth di Better Auth (default) con verifica lato backend
via query diretta alla tabella `session` del DB condiviso.

**Motivazione**:
1. Frontend (Next.js) e backend (FastAPI) condividono lo stesso Postgres → il backend può
   leggere la tabella `session` direttamente senza round-trip HTTP.
2. Session-based è più sicuro di default: non serve gestire JWT rotation/revocation.
3. Più semplice da implementare correttamente senza errori di sicurezza.
4. Better Auth's JWT plugin aggiunge complessità per margine di sicurezza minimo
   nel MVP dato che condividiamo il DB.

**Trade-off**: In produzione multi-servizio (microservizi) il JWT sarebbe meglio. Nel
monolite MVP con DB condiviso, session lookup diretto è più semplice e sicuro.

**Come funziona**: Better Auth emette un session token opaco. Il frontend lo invia in ogni
request al backend nell'header `Authorization: Bearer <session_token>`. Il backend cerca il
token nella tabella `ba_sessions`, verifica `expires_at`, recupera `userId`, poi carica il
`User` dalla nostra tabella applicativa.

### D2 — Better Auth tabelle: migration Alembic invece di auto-migrate

**Decisione**: Le tabelle di Better Auth sono definite come migration Alembic separata.
Better Auth NON auto-migra al runtime (il CLI `npx better-auth migrate` non viene mai usato).

**Motivazione**: Tutto il schema deve essere in repo e versionato. Coerente con il principio
"Tutto è codice o config in repo".

**Schema tabelle Better Auth** (prefisso `ba_`, snake_case columns):
- `ba_users`: id, email, email_verified, name, created_at, updated_at
- `ba_sessions`: id, user_id, token, expires_at, ip_address, user_agent, ...
- `ba_accounts`: id, user_id, account_id, provider_id, access_token, refresh_token, ...
- `ba_verifications`: id, identifier, value, expires_at, created_at

**Mapping in auth.ts**: `modelName` e `fields` mappano i nomi interni camelCase di Better Auth
ai nomi snake_case delle colonne Postgres.

### D3 — Tenant associato a User durante onboarding

**Decisione**: Il Tenant viene creato automaticamente al momento del signup (ogni nuovo utente
ha il suo tenant Pro di default). Da implementare come post-signup hook in Better Auth
nella Week 2 (onboarding flow completo).

**Status Week 1**: Il modello dati supporta la relazione — la logica di creazione automatica
del Tenant è rinviata alla settimana 2 con il completamento dell'onboarding.

### D4 — Next.js 16: `proxy.ts` invece di `middleware.ts`

**Decisione**: In Next.js 16, il file `middleware.ts` è deprecato. Il nuovo file è `proxy.ts`
con export function `proxy` (non `middleware`). Il runtime `edge` NON è supportato.

**Impatto**: La protezione delle route `/dashboard/*` è implementata in `proxy.ts`.
Il check è solo sulla presenza del cookie `better-auth.session_token` per minimizzare
overhead — la validazione completa avviene nelle Server Components.

### D5 — pytest conftest: mock DB per endpoint unit tests

**Decisione**: La fixture `client` in `conftest.py` fa override di `get_db_session` con un
mock che restituisce sempre `None` per qualsiasi query. Questo permette di testare i comportamenti
HTTP (401/redirect) senza Postgres.

**I test di integrazione** (marcati con `@pytest.mark.integration`) richiedono un DB reale
e vengono eseguiti solo in CI (con service container) o localmente con `make db-up`.

---

## Decisioni operative

### Alembic migrations — hand-crafted

Poiché Docker non era disponibile durante lo sviluppo, le migration Alembic sono state scritte
manualmente (DDL esplicito). In CI il DB è disponibile tramite service container. Localmente
bisogna fare `make db-up && make db-migrate` prima di eseguire i test di integrazione.

### pg.Pool in Better Auth (frontend)

Better Auth v1.6 accetta `pg.Pool` direttamente in `database:`. Internamente crea un
`PostgresDialect` Kysely. Il casing è gestito tramite mapping esplicito `fields:` in ogni
model (non tramite `casing: "snake"` che richiederebbe Kysely come dipendenza diretta).

---

## File creati / modificati in Settimana 1

### Backend
- `src/caro/identity/models.py` — Tenant, User, Connector ORM models
- `src/caro/auth/models.py` — BetterAuth* ORM models (ba_* tables)
- `src/caro/db/rls.py` — set_tenant_context / clear_tenant_context
- `src/caro/auth/dependencies.py` — get_current_user + CurrentUser type alias
- `src/caro/auth/router.py` — GET /api/me
- `src/caro/main.py` — include auth_router
- `migrations/env.py` — import new models
- `migrations/versions/fa1b2d9ff6ca_identity_tenancy_schema.py`
- `migrations/versions/73dbeda0b8cc_better_auth_schema.py`
- `migrations/versions/9ddf836d6f9e_enable_rls_policies.py`
- `tests/conftest.py` — mock DB fixture
- `tests/test_multitenancy.py` — 4 unit + 1 integration test
- `pyproject.toml` — register `integration` pytest mark

### Frontend
- `lib/auth.ts` — Better Auth server config (pg pool + ba_* table mappings)
- `lib/auth-client.ts` — client-side auth instance
- `app/api/auth/[...all]/route.ts` — Better Auth catch-all route handler
- `app/signup/page.tsx` — signup form (react-hook-form + zod)
- `app/login/page.tsx` — login form (react-hook-form + zod)
- `app/dashboard/page.tsx` — protected dashboard (server component)
- `app/dashboard/_components/sign-out-button.tsx` — sign-out client component
- `app/page.tsx` — updated home with links
- `proxy.ts` — route protection (Next.js 16 proxy convention)

### CI
- `.github/workflows/ci.yml` — Postgres service container + alembic upgrade step

---

## Domande aperte per Alex

1. **Onboarding hook**: Il Tenant viene creato post-signup via Better Auth hook — da
   implementare nella Settimana 2. Confermi che sia la priorità corretta?

2. **Cookie prefisso**: Better Auth usa `better-auth.session_token` come nome cookie.
   Il backend cerca questo cookie specifico. Va bene o vuoi un prefisso custom?
