#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# dev.sh — avvia l'intero stack Caro in locale
#
# Uso:
#   ./dev.sh           # avvio normale (LLM reale)
#   MOCK_LLM=true ./dev.sh   # usa risposte mock (no chiave OpenRouter)
#
# Ctrl+C ferma tutto.
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ── colori ───────────────────────────────────────────────────────────────────
RED='\033[0;31m'; YELLOW='\033[0;33m'; CYAN='\033[0;36m'
GREEN='\033[0;32m'; MAGENTA='\033[0;35m'; RESET='\033[0m'; BOLD='\033[1m'

log()  { echo -e "${BOLD}[dev]${RESET}     $*"; }
ok()   { echo -e "${GREEN}[dev]${RESET}  ✓ $*"; }
warn() { echo -e "${YELLOW}[dev]${RESET}  ⚠ $*"; }
err()  { echo -e "${RED}[dev]${RESET}  ✗ $*" >&2; }

tag_stream() {          # usage: tag_stream COLOR "[label]" < fd
  local color="$1" label="$2"
  while IFS= read -r line; do
    echo -e "${color}${label}${RESET}  ${line}"
  done
}

# ── directory base ────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"
FRONTEND_DIR="$SCRIPT_DIR/frontend"
OPS_DIR="$SCRIPT_DIR/ops"

# ── prerequisiti ─────────────────────────────────────────────────────────────
for cmd in docker uv npm; do
  if ! command -v "$cmd" &>/dev/null; then
    err "prerequisito mancante: $cmd"
    exit 1
  fi
done

# ── MOCK_LLM ─────────────────────────────────────────────────────────────────
MOCK_LLM="${MOCK_LLM:-false}"
if [[ "$MOCK_LLM" == "true" ]]; then
  warn "MOCK_LLM=true — nessuna chiamata LLM reale"
fi
export MOCK_LLM

# ── cleanup: kill tutti i figli quando lo script termina ─────────────────────
PIDS=()
cleanup() {
  echo ""
  log "Arresto servizi..."

  # ferma processi locali
  for pid in "${PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
  done

  # ferma worker docker
  docker compose -f "$OPS_DIR/docker-compose.dev.yml" --profile worker \
    stop worker 2>/dev/null || true

  log "Tutto fermato. Ciao!"
  exit 0
}
trap cleanup INT TERM

# ─────────────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}╔══════════════════════════════════════╗${RESET}"
echo -e "${BOLD}║         Caro — dev stack           ║${RESET}"
echo -e "${BOLD}╚══════════════════════════════════════╝${RESET}"
echo ""

# ── 1. Postgres ───────────────────────────────────────────────────────────────
log "Avvio Postgres..."
docker compose -f "$OPS_DIR/docker-compose.dev.yml" \
  --env-file "$OPS_DIR/.env.dev" \
  up -d postgres 2>&1 | tag_stream "$CYAN" "[postgres]"

# aspetta health check
log "Attendo che Postgres sia pronto..."
WAIT=0
until docker compose -f "$OPS_DIR/docker-compose.dev.yml" \
      exec -T postgres pg_isready -U cosai -d cosai_dev &>/dev/null; do
  sleep 1
  WAIT=$((WAIT+1))
  if [[ $WAIT -ge 30 ]]; then
    err "Postgres non risponde dopo 30s"
    exit 1
  fi
done
ok "Postgres pronto"

# ── 2. Migrazioni Alembic ─────────────────────────────────────────────────────
log "Applico migrazioni Alembic..."
(cd "$BACKEND_DIR" && uv run alembic upgrade head 2>&1) \
  | tag_stream "$CYAN" "[migrate]"
ok "Migrazioni applicate"

# ── 2b. Schema Procrastinate ──────────────────────────────────────────────────
# procrastinate schema --apply non è idempotente: fallisce se i tipi esistono già.
# Il || true nella subshell ignora l'errore "already exists" (schema già presente).
log "Applico schema Procrastinate (job queue)..."
(cd "$BACKEND_DIR" && PYTHONPATH=src uv run procrastinate \
  --app=caro.jobs.app.procrastinate_app schema --apply 2>&1 || true) \
  | grep -v "already exists" \
  | tag_stream "$MAGENTA" "[procr]  "
ok "Schema Procrastinate pronto"

# ── 3. Worker Procrastinate ───────────────────────────────────────────────────
log "Avvio worker Procrastinate (locale)..."
(
  cd "$BACKEND_DIR"
  PYTHONPATH=src:. uv run procrastinate \
    --app=caro.jobs.app.procrastinate_app \
    worker --queues=memory,auto_fetch,email_monitor 2>&1
) | tag_stream "$MAGENTA" "[worker] " &
WORKER_PID=$!
PIDS+=("$WORKER_PID")
ok "Worker avviato (PID $WORKER_PID)"

# ── 4. Backend FastAPI ────────────────────────────────────────────────────────
log "Avvio backend FastAPI su :8000..."
(
  cd "$BACKEND_DIR"
  PYTHONPATH=src:. MOCK_LLM="$MOCK_LLM" uv run uvicorn \
    caro.main:app --reload --port 8000 \
    --reload-dir src 2>&1
) | tag_stream "$CYAN" "[backend]" &
BACKEND_PID=$!
PIDS+=("$BACKEND_PID")
ok "Backend avviato (PID $BACKEND_PID)"

# ── 5. Frontend Next.js ───────────────────────────────────────────────────────
log "Avvio frontend Next.js su :3000..."
(
  cd "$FRONTEND_DIR"
  npm run dev 2>&1
) | tag_stream "$GREEN" "[frontend]" &
FRONTEND_PID=$!
PIDS+=("$FRONTEND_PID")
ok "Frontend avviato (PID $FRONTEND_PID)"

# ── pronto ────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}Stack attivo:${RESET}"
echo -e "  ${CYAN}Backend${RESET}   → http://localhost:8000"
echo -e "  ${GREEN}Frontend${RESET}  → http://localhost:3000"
echo -e "  ${MAGENTA}Worker${RESET}    → queues: memory, auto_fetch, email_monitor"
echo -e "  ${CYAN}Postgres${RESET}  → localhost:5432"
echo ""
echo -e "  ${YELLOW}Ctrl+C per fermare tutto${RESET}"
echo ""

# ── attendi tutti i processi in background ────────────────────────────────────
wait
