.PHONY: setup dev-backend dev-frontend test lint format \
        db-up db-down db-reset db-shell db-migrate db-migrate-create \
        install-hooks deploy help

# ── paths ────────────────────────────────────────────────────────────────────
BACKEND_DIR  := backend
FRONTEND_DIR := frontend
OPS_DIR      := ops

# ── meta ─────────────────────────────────────────────────────────────────────
help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'

# ── setup ────────────────────────────────────────────────────────────────────
setup: install-hooks  ## Install all dev tooling and hooks
	@echo "✓ dev environment ready"

install-hooks:  ## Install pre-commit hooks (run + commit-msg)
	cd $(BACKEND_DIR) && uv run pre-commit install
	cd $(BACKEND_DIR) && uv run pre-commit install --hook-type commit-msg

# ── dev servers ──────────────────────────────────────────────────────────────
dev:  ## Start full stack (Postgres + migrations + worker + backend + frontend)
	./dev.sh

dev-mock:  ## Start full stack with MOCK_LLM=true (no OpenRouter calls)
	MOCK_LLM=true ./dev.sh

dev-backend:  ## Start FastAPI dev server only on :8000 (set MOCK_LLM=true to skip real LLM calls)
	cd $(BACKEND_DIR) && PYTHONPATH=src uv run uvicorn caro.main:app --reload --port 8000

dev-frontend:  ## Start Next.js dev server only on :3000
	cd $(FRONTEND_DIR) && npm run dev

# ── test / lint ──────────────────────────────────────────────────────────────
test:  ## Run full test suite
	cd $(BACKEND_DIR) && uv run pytest

lint:  ## Run all linters
	cd $(BACKEND_DIR) && uv run ruff check src tests
	cd $(FRONTEND_DIR) && npm run lint

format:  ## Auto-format all code
	cd $(BACKEND_DIR) && uv run ruff format src tests
	cd $(FRONTEND_DIR) && npm run format

# ── database ─────────────────────────────────────────────────────────────────
db-up:  ## Start local Postgres in Docker
	cd $(OPS_DIR) && docker compose -f docker-compose.dev.yml --env-file .env.dev up -d

db-down:  ## Stop local Postgres
	cd $(OPS_DIR) && docker compose -f docker-compose.dev.yml down

db-reset:  ## ⚠ Wipe and recreate local DB (asks for confirmation)
	@read -p "This will DELETE all local data. Continue? [y/N] " confirm && \
	[ "$$confirm" = "y" ] || [ "$$confirm" = "Y" ] || (echo "Aborted." && exit 1)
	cd $(OPS_DIR) && docker compose -f docker-compose.dev.yml down -v
	cd $(OPS_DIR) && docker compose -f docker-compose.dev.yml --env-file .env.dev up -d

db-shell:  ## Open psql shell in running Postgres container
	docker exec -it ops-postgres-1 psql -U cosai -d cosai_dev

db-migrate:  ## Apply Alembic migrations to head
	cd $(BACKEND_DIR) && uv run alembic upgrade head

db-migrate-create:  ## Create new Alembic revision (usage: make db-migrate-create m="my message")
	cd $(BACKEND_DIR) && uv run alembic revision --autogenerate -m "$(m)"

# ── deploy ───────────────────────────────────────────────────────────────────
deploy:  ## Deploy to production VPS (not implemented yet)
	@echo "deploy: not implemented yet"
