#!/bin/bash
# CoreOps — script di deploy completo
# Eseguire dalla directory /home/ubuntu/CoreOps/
set -euo pipefail

REPO_DIR="/home/ubuntu/CoreOps"
VENV="$REPO_DIR/.venv"
STATIC_DIR="/var/www/coreops"
REQ_HASH_FILE="/tmp/coreops_req_hash"

# ── Colori ────────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; BOLD='\033[1m'; NC='\033[0m'
log()   { echo -e "${GREEN}▸${NC} $*"; }
warn()  { echo -e "${YELLOW}⚠${NC}  $*"; }
error() { echo -e "${RED}✗${NC}  $*" >&2; exit 1; }
step()  { echo -e "\n${BOLD}$*${NC}"; }

# ── Prerequisiti ──────────────────────────────────────────────────────────────
cd "$REPO_DIR" || error "Directory $REPO_DIR non trovata. Esegui lo script dalla VPS."

[ -d "$VENV" ] || error "Virtualenv non trovato in $VENV. Esegui prima: python3 -m venv .venv"
command -v npm &>/dev/null || error "npm non trovato. Installa Node.js >= 18."

# ── Setup sudoers (one-time) ──────────────────────────────────────────────────
# Il processo uvicorn gira come ubuntu senza TTY: senza NOPASSWD le chiamate
# sudo da subprocess fallirebbero silenziosamente.
SUDOERS_FILE="/etc/sudoers.d/coreops-deploy"
if [ ! -f "$SUDOERS_FILE" ]; then
    step "Setup · Regola sudoers (one-time)"
    printf 'ubuntu ALL=(ALL) NOPASSWD: /usr/bin/systemctl, /usr/sbin/nginx, /bin/cp, /bin/rm, /bin/ln, /usr/bin/tee\n' \
        | sudo tee "$SUDOERS_FILE" > /dev/null
    sudo chmod 0440 "$SUDOERS_FILE"
    log "Regola sudoers installata in $SUDOERS_FILE"
fi

# ── 1. Git pull ───────────────────────────────────────────────────────────────
step "1/5 · Aggiornamento codice"
BEFORE=$(git rev-parse --short HEAD)
git pull
AFTER=$(git rev-parse --short HEAD)
if [ "$BEFORE" = "$AFTER" ]; then
    log "Nessuna modifica (HEAD: $AFTER)"
else
    log "Aggiornato $BEFORE → $AFTER"
    git log --oneline "$BEFORE".."$AFTER"
fi

# ── 2. Dipendenze Python (solo se requirements cambiate) ──────────────────────
step "2/5 · Dipendenze Python"
REQ_HASH=$(sha256sum requirements.txt dashboard/requirements.txt 2>/dev/null \
           | sha256sum | cut -d' ' -f1)
PREV_HASH=$(cat "$REQ_HASH_FILE" 2>/dev/null || echo "")

if [ "$REQ_HASH" != "$PREV_HASH" ]; then
    log "Requirements modificati — pip install in corso..."
    "$VENV/bin/pip" install -q -r requirements.txt
    "$VENV/bin/pip" install -q -r dashboard/requirements.txt
    echo "$REQ_HASH" > "$REQ_HASH_FILE"
    log "Dipendenze aggiornate."
else
    log "Requirements invariati — pip install saltato."
fi

# ── 3. Build frontend ─────────────────────────────────────────────────────────
step "3/5 · Build frontend SvelteKit"
cd "$REPO_DIR/dashboard/frontend"
log "npm install..."
npm install --silent
log "npm run build..."
npm run build
cd "$REPO_DIR"
log "Build completato → dashboard/frontend/build/"

# ── 4. Deploy file statici ────────────────────────────────────────────────────
step "4/5 · Deploy file statici"
sudo mkdir -p "$STATIC_DIR"
sudo rm -rf "${STATIC_DIR:?}"/*
sudo cp -r dashboard/frontend/build/* "$STATIC_DIR/"
sudo chown -R www-data:www-data "$STATIC_DIR"
log "File statici copiati in $STATIC_DIR."

# ── 5. Riavvio servizi ────────────────────────────────────────────────────────
step "5/5 · Riavvio servizi"
restart_svc() {
    local svc="$1"
    if systemctl is-enabled "$svc" &>/dev/null; then
        sudo systemctl restart "$svc" \
            && log "$svc riavviato." \
            || warn "$svc: riavvio fallito (controlla: journalctl -u $svc -n 20)"
    else
        warn "$svc non abilitato — skip. Abilitalo con: sudo systemctl enable $svc"
    fi
}
restart_svc coreops
restart_svc coreops-dashboard

# ── Riepilogo ─────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}══════════════════════════════════════${NC}"
echo -e "${BOLD}  Stato servizi post-deploy            ${NC}"
echo -e "${BOLD}══════════════════════════════════════${NC}"
for svc in coreops coreops-dashboard nginx; do
    STATUS=$(systemctl is-active "$svc" 2>/dev/null || echo "non installato")
    if [ "$STATUS" = "active" ]; then
        echo -e "  ${GREEN}●${NC} ${BOLD}$svc${NC}: $STATUS"
    else
        echo -e "  ${RED}●${NC} ${BOLD}$svc${NC}: $STATUS"
    fi
done
echo -e "${BOLD}══════════════════════════════════════${NC}"
echo ""
echo -e "${GREEN}Deploy completato!${NC} HEAD: $(git rev-parse --short HEAD)"
