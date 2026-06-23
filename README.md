# Caro — Chief of Staff AI

AI assistant for C-level executives without a dedicated personal assistant. Reads mail, prepares replies in your style, manages calendar and travel, remembers everything about your people. Never acts without your explicit approval.

→ [Product Definition](docs/01-product-definition.md) | [Architecture](docs/02-architecture.md)

---

## Prerequisites

- **Python 3.12** (via pyenv: `pyenv install 3.12`)
- **Node 20 LTS** (via nvm: `nvm install 20 && nvm use 20`)
- **Docker Desktop** (download from docker.com)
- **uv** (`curl -LsSf https://astral.sh/uv/install.sh | sh`)
- **git**, **make**

---

## Setup

```bash
# 1. Clone
git clone https://github.com/alex-casapu/Caro.git && cd Caro

# 2. Install dev tools and hooks
make setup

# 3. Copy and fill env files
cp ops/.env.dev.example ops/.env.dev
cp backend/.env.example backend/.env
cp frontend/.env.local.example frontend/.env.local

# 4. Start local Postgres
make db-up

# 5. Run migrations
make db-migrate

# 6. Start backend (in a terminal)
make dev-backend

# 7. Start frontend (in another terminal)
make dev-frontend
```

Open [http://localhost:3000](http://localhost:3000) for the frontend and [http://localhost:8000/health](http://localhost:8000/health) for the backend.

---

## Project structure

```
Caro/
├── backend/                  Python 3.12 + FastAPI monolith
│   ├── src/caro/           Application source
│   │   ├── main.py           FastAPI entrypoint
│   │   ├── config.py         Pydantic settings
│   │   ├── core/             Logging, dependencies
│   │   ├── auth/             Identity & Session (stub)
│   │   ├── conversation/     Conversation Service (stub)
│   │   ├── memory/           Memory Service (stub)
│   │   ├── orchestrator/     LangGraph Orchestrator (stub)
│   │   ├── tool_runner/      Tool Runner (stub)
│   │   ├── action_gate/      Action Approval Gate (stub)
│   │   ├── privacy_router/   Privacy Router — ONLY LLM caller (stub)
│   │   ├── mcp_clients/      MCP Connector Layer (stub)
│   │   ├── identity/         Identity helpers (stub)
│   │   ├── channel_gateway/  Channel Gateway (stub)
│   │   └── db/               SQLAlchemy engine + session
│   ├── migrations/           Alembic migrations
│   └── tests/                pytest test suite
├── frontend/                 Next.js 14+ App Router + Tailwind
├── ops/                      Docker Compose, DB init scripts
├── .github/                  GitHub Actions CI + templates
├── docs/                     Architecture & product docs
│   └── dev-log/              Weekly engineering log
└── Makefile                  Top-level orchestration
```

---

## Make targets

| Target | Description |
|--------|-------------|
| `make setup` | Install pre-commit hooks and dev tools |
| `make dev-backend` | Start FastAPI dev server (port 8000) |
| `make dev-frontend` | Start Next.js dev server (port 3000) |
| `make test` | Run full test suite |
| `make lint` | Run ruff + biome checks |
| `make format` | Auto-format Python + TypeScript |
| `make db-up` | Start local Postgres in Docker |
| `make db-down` | Stop local Postgres |
| `make db-reset` | Wipe and recreate local DB |
| `make db-migrate` | Apply Alembic migrations |
| `make db-shell` | Open psql shell |
| `make install-hooks` | Install pre-commit hooks |

---

## License

Proprietary. See [LICENSE](LICENSE).
