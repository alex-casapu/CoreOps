# Caro Backend

FastAPI + Python 3.12 monolith. Requires Python 3.12 and uv.

## Quickstart

```bash
# Install dependencies
uv sync --extra dev

# Copy env
cp .env.example .env

# Run dev server (from project root: make dev-backend)
uv run uvicorn caro.main:app --reload --port 8000

# Run tests
uv run pytest

# Lint
uv run ruff check src tests

# Type check
uv run mypy src
```

## Structure

```
src/caro/
├── main.py              FastAPI app factory
├── config.py            Pydantic Settings
├── core/                Logging, FastAPI dependencies
├── auth/                Identity & Session (Settimana 1+)
├── conversation/        Conversation Service (Settimana 1+)
├── memory/              Memory Service (Settimana 2+)
├── orchestrator/        LangGraph Orchestrator (Settimana 2+)
├── tool_runner/         Tool Runner (Settimana 3+)
├── action_gate/         Action Approval Gate (Settimana 3+)
├── privacy_router/      Privacy Router — ONLY LLM caller (Settimana 1+)
├── mcp_clients/         MCP Connector Layer (Settimana 4+)
├── identity/            Identity helpers (Settimana 1+)
├── channel_gateway/     Channel Gateway (Settimana 1+)
└── db/                  SQLAlchemy async engine + session
```
