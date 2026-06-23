# Settimana 1 — Identità & Auth

**Obiettivo**: Backend FastAPI con multi-tenancy + auth funzionante via Better Auth. Niente intelligenza ancora — solo l'impalcatura di sicurezza su cui costruire tutto il resto.

**Invarianti principali**: 1 (identità singola), 6 (multi-tenancy RLS day-1)

**ADR di riferimento**: ADR-006 (RLS), ADR-014 (auth → Better Auth)

---

## Acceptance criteria

- [ ] Utente può fare signup + login via UI Better Auth nel frontend
- [ ] Multi-tenancy RLS testata: tenant A non vede record tenant B (test che fallisce se questa garanzia non è rispettata)
- [ ] CI verde su tutti i job (con Postgres service container)
- [ ] Backend espone `GET /me` protetto da JWT Better Auth
- [ ] `make db-up && make db-migrate` porta il DB a schema completo

---

## Task dettagliati

### 1.1 — Schema identità & tenancy

**File**: `backend/src/caro/identity/models.py`

Modelli SQLAlchemy:

```python
class Tenant(Base):
    id: uuid (PK, server default gen_random_uuid())
    name: str(255)
    plan_tier: Enum("pro", "business", "enterprise") default "pro"
    created_at: datetime server_default now()
    deleted_at: datetime nullable

class User(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    email: str(255) unique
    name: str(255)
    role: Enum("owner", "admin", "member") default "member"
    created_at: datetime
    deleted_at: datetime nullable

class Connector(Base):
    id: uuid (PK)
    tenant_id: uuid FK→Tenant
    user_id: uuid FK→User
    provider: Enum("gmail", "gcal")
    oauth_token_encrypted: str (text, cifrato a riposo)
    status: Enum("active", "revoked", "error") default "active"
    created_at: datetime
    updated_at: datetime
```

Genera migration Alembic: `make db-migrate-create m="identity_tenancy_schema"`.
Verifica: `make db-up && make db-migrate` senza errori.

### 1.2 — Row-Level Security

**Strategia**: ogni tabella tenant-scoped ottiene RLS policy basata su variabile di sessione Postgres `app.current_tenant_id`.

In `backend/src/caro/db/rls.py`:
- Funzione `setup_rls_policies(connection)` che esegue le policy DDL
- Funzione `set_tenant_context(session, tenant_id)` che fa `SET LOCAL app.current_tenant_id = '...'`

In una migration dedicata `enable_rls_policies`:
```sql
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON users
  USING (tenant_id = current_setting('app.current_tenant_id')::uuid);
-- idem per connectors
```

In `backend/src/caro/db/session.py`: dependency `get_tenant_db_session(current_user)` che chiama `set_tenant_context` dopo auth.

### 1.3 — Integrazione Better Auth nel frontend

**File**: `frontend/lib/auth.ts`

```typescript
import { betterAuth } from "better-auth";
import { Pool } from "pg";

export const auth = betterAuth({
  database: new Pool({ connectionString: process.env.DATABASE_URL }),
  emailAndPassword: { enabled: true },
  secret: process.env.BETTER_AUTH_SECRET,
  baseURL: process.env.BETTER_AUTH_URL,
});
```

**File**: `frontend/app/api/auth/[...all]/route.ts` — handler Better Auth.

Installa: `npm install better-auth pg`.

### 1.4 — Tabelle Better Auth come migration Alembic

Better Auth ha il suo schema (users, sessions, accounts, verifications). Strategia scelta:
creare migration Alembic `better_auth_schema` che crea le tabelle che Better Auth si aspetta,
così l'intero schema è in repo e versionato. Better Auth non crea tabelle in autonomia
(configura `createTableIfNotExists: false` o usare `disableMigrations: true`).

Verificare le tabelle richieste da Better Auth dal loro codice sorgente.

### 1.5 — JWT validation lato backend

**File**: `backend/src/caro/auth/dependencies.py`

```python
async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    # Verifica JWT firmato con BETTER_AUTH_SECRET
    # Estrae user_id
    # Fetcha User dal DB con RLS context impostato
    ...
```

**Endpoint protetto**: `GET /api/me` → restituisce `{id, email, name, tenant_id, role}`.

### 1.6 — UI base auth (frontend)

Pagine:
- `frontend/app/signup/page.tsx` — form signup con email/password via Better Auth client
- `frontend/app/login/page.tsx` — form login
- `frontend/app/dashboard/page.tsx` — placeholder protetta

**Middleware**: `frontend/middleware.ts` — redirige a `/login` se sessione non valida, su path `/dashboard` e `/chat` (e qualsiasi path protected da definire).

### 1.7 — Test E2E multi-tenancy

**File**: `backend/tests/test_multitenancy.py`

```python
async def test_tenant_isolation():
    # Setup: crea tenant A + user A, tenant B + user B
    # User A crea un record (es. uno User figlio in tenant A)
    # User B si autentica (tenant B in context)
    # Query per i record di tenant A → result MUST be empty
    assert len(result) == 0  # RLS garantisce isolamento
```

### 1.8 — CI update con Postgres service

In `.github/workflows/ci.yml`, job `backend`:
- Aggiungi `services.postgres` con immagine `pgvector/pgvector:pg16`
- Aggiungi step `make db-migrate` prima di pytest
- Aggiorna env vars del job con DATABASE_URL che punta al service

---

## Note di implementazione

- Better Auth documenta le sue tabelle su https://www.better-auth.com/docs/concepts/database
- Il `BETTER_AUTH_SECRET` deve essere condiviso tra frontend e backend (variabile d'ambiente su entrambi)
- JWT Better Auth è standard — `python-jose` nel backend può verificarlo senza SDK proprietario
- RLS va abilitata con utente superuser; in prod l'utente applicativo non deve avere BYPASSRLS
- Per il dev locale: l'utente DB `cosai` non deve avere SUPERUSER (verifica in `init-db.sql`)
