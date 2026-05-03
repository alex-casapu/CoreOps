# CoreOps — Documentazione

CoreOps è un agente AI accessibile via Telegram che controlla una VPS Ubuntu Oracle.
Riceve messaggi in linguaggio naturale e può eseguire operazioni reali sul server: comandi shell, deploy di applicazioni, lettura di log, monitoraggio risorse.

- **Bot Telegram:** @CoreOps_casapu_bot
- **Repo GitHub:** https://github.com/alex-casapu/CoreOps
- **VPS:** Ubuntu 24.04, Oracle Cloud, `/home/ubuntu/CoreOps/`

---

## Architettura

```
Telegram
  └── bot.py
        ├── _monitor_vps()          loop background: alert disco/RAM/servizi
        └── handle_message()
              └── agent.py
                    ├── _route()              LLM router (gpt-4o-mini, senza tool)
                    ├── _get_history()        sliding window: ultimi 10 msg dal db
                    ├── ObserverAgent         gpt-4o-mini  — tool di sola lettura
                    └── OperatorAgent         claude-sonnet-4-5 — tool operativi
                          ├── tools/shell.py
                          ├── tools/system.py
                          └── tools/deploy.py
```

Il bot gira **direttamente sulla VPS**, quindi tutti i tool eseguono comandi in locale.

---

## Flusso di una richiesta

```
Messaggio Telegram
  → bot.py verifica OWNER_ID
  → _get_history() legge ultimi 10 msg dal db SQLite
  → _route() chiama gpt-4o-mini → risponde "OBSERVER" o "OPERATOR"
  → l'agente selezionato esegue con history in contesto
  → risposta inviata a Telegram (spezzata se > 4000 caratteri)
```

---

## Struttura file

```
CoreOps/
├── bot.py                  Entry point — Telegram polling + monitoring proattivo
├── agent.py                Router LLM, dual agent, sliding window, tool registry
├── coreops.service         Unit systemd per avvio automatico del bot
├── tools/
│   ├── shell.py            Tool: esecuzione comandi bash
│   ├── system.py           Tool: stato VPS (CPU, RAM, disco, servizi, log, porte)
│   ├── deploy.py           Tool: auto-deploy da GitHub (Python/Node/Docker/static)
│   └── claude_code.py      Tool: Claude Code CLI (DISABILITATO — da riattivare)
├── dashboard/              Backend FastAPI — dashboard web
│   ├── main.py             Entry point FastAPI (CORS, JWT middleware, router mount)
│   ├── auth/
│   │   ├── google.py       Google OAuth2 flow (login + callback)
│   │   └── jwt.py          Generazione e validazione JWT (python-jose, 7gg)
│   ├── routers/
│   │   ├── metrics.py      GET /api/metrics — CPU, RAM, disco, uptime
│   │   ├── processes.py    GET /api/processes — top processi per CPU
│   │   ├── deployments.py  CRUD /api/deployments — start/stop/restart/logs
│   │   └── agents.py       GET /api/agents/status|history — stato bot e conversazioni
│   ├── models/
│   │   └── db.py           SQLite: users, invites, sessions (aiosqlite)
│   ├── ws/
│   │   └── feed.py         WebSocket /ws/feed — broadcast eventi real-time
│   └── requirements.txt    Dipendenze dashboard (fastapi, uvicorn, python-jose, …)
├── requirements.txt        Dipendenze Python con versioni pinned
├── .env                    Secrets (non in git)
├── .env.example            Template secrets
└── DOCUMENTATION.md        Questo file
```

### Percorsi sulla VPS

| Percorso | Contenuto |
|---|---|
| `/home/ubuntu/CoreOps/` | Directory del progetto |
| `/home/ubuntu/CoreOps/agno.db` | Database SQLite con cronologia conversazioni |
| `/home/ubuntu/CoreOps/.env` | Variabili d'ambiente (secrets) |
| `/home/ubuntu/deployments/` | Applicazioni deployate da CoreOps |
| `/home/ubuntu/coreops.log` | Log del bot in tempo reale |
| `/etc/systemd/system/coreops-*.service` | Servizi systemd delle app deployate |
| `/etc/nginx/sites-available/coreops-*` | Config nginx delle app deployate |

---

## Variabili d'ambiente (`.env`)

| Variabile | Descrizione |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token del bot da @BotFather |
| `OPENROUTER_API_KEY` | Chiave API OpenRouter per accedere ai modelli AI |
| `GOOGLE_CLIENT_ID` | Client ID OAuth2 da Google Cloud Console |
| `GOOGLE_CLIENT_SECRET` | Client Secret OAuth2 da Google Cloud Console |
| `JWT_SECRET` | Stringa casuale (min 32 char) per firmare i JWT della dashboard |
| `DASHBOARD_URL` | URL pubblico della dashboard (es. `https://coreops.casapu.net`) |

---

## Dual Agent + LLM Router

Per ottimizzare costi e sicurezza, l'architettura usa due agenti distinti con tool segregati, selezionati da un router LLM leggero.

### Router

Una chiamata a `gpt-4o-mini` **senza tool** analizza il messaggio e risponde solo con `OBSERVER` o `OPERATOR`. La decisione tiene conto anche degli ultimi 4 messaggi di storia per contestualizzare richieste ambigue.

System prompt del router:
> "Sei il router di CoreOps. Hai a disposizione:
> - OBSERVER (gpt-4o-mini): domande generiche, lettura log, stato server, lista deploy.
> - OPERATOR (claude-sonnet-4-5): comandi shell, deploy da GitHub, stop/restart servizi.
> Rispondi SOLO con OBSERVER o OPERATOR."

### ObserverAgent — `openai/gpt-4o-mini`

Agente di **sola lettura**. Non può modificare lo stato del server.

Tool assegnati:
- `get_system_status` — CPU, RAM, disco, uptime, load
- `list_services` — servizi systemd attivi e failed
- `get_logs` — ultimi N log di un servizio
- `get_open_ports` — porte TCP in ascolto
- `list_deployments` — lista app deployate con stato

### OperatorAgent — `anthropic/claude-sonnet-4-5`

Agente **operativo**. Modifica lo stato del server. Istruito a chiedere conferma prima di operazioni distruttive.

Tool assegnati:
- `run_shell` — esecuzione comandi bash arbitrari
- `deploy_repo` — auto-deploy da GitHub
- `stop_deployment` — ferma un'app deployata
- `restart_deployment` — riavvia un'app deployata

---

## Memoria — Sliding Window

La cronologia è salvata in `agno.db` (SQLite, gestito da Agno).

- `add_history_to_context=False` su entrambi gli agenti — Agno non inietta l'intera storia automaticamente
- `_get_history()` legge direttamente il db e restituisce gli **ultimi 10 messaggi** (user + assistant)
- La finestra viene passata come `additional_messages` all'agente selezionato
- Al router vengono passati solo gli ultimi 4 messaggi (sufficiente per contestualizzare)
- La memoria persiste tra i riavvii del bot

---

## Tool — Dettaglio

### `run_shell`

Esegue qualsiasi comando bash sulla VPS.

| Parametro | Default | Descrizione |
|---|---|---|
| `command` | obbligatorio | Comando bash (supporta pipe, `&&`, redirect) |
| `working_dir` | `/home/ubuntu` | Directory di lavoro |
| `timeout` | `60` | Timeout in secondi |

Restituisce stdout + stderr con exit code. Exit 0 = successo.

### `get_system_status`

Snapshot risorse: uptime, load average, CPU%, RAM (usata/totale), disco su `/`.

### `list_services`

`systemctl list-units` filtrato per `running` e `failed`.

### `get_logs`

`journalctl -u <service> -n <lines>`. Funziona con qualsiasi servizio systemd inclusi `coreops-*`.

### `get_open_ports`

`ss -tlnp` — porte TCP in ascolto con processi associati.

### `deploy_repo`

Clona una repo GitHub e la mette online configurando systemd e nginx automaticamente.

**Flusso:**
```
git clone / git pull
  → rilevamento stack:
      Dockerfile        → Docker
      requirements.txt  → Python (FastAPI/Flask/altro)
      package.json      → Node.js
      nessuno           → Static HTML
  → setup (pip install / npm install / docker build)
  → creazione / aggiornamento servizio systemd coreops-<nome>
  → creazione / aggiornamento config nginx con reverse proxy
  → nginx reload
  → restituzione URL
```

**Entry point Python:** cerca `main.py`, `app.py`, `server.py`, `wsgi.py`. Se contiene FastAPI/uvicorn, usa `uvicorn`; altrimenti `python <file>`.

**Naming convention:**
- Servizio: `coreops-<nome-repo>.service`
- Nginx: `/etc/nginx/sites-available/coreops-<nome-repo>`
- Codice: `/home/ubuntu/deployments/<nome-repo>/`

| Parametro | Default | Descrizione |
|---|---|---|
| `github_url` | obbligatorio | URL repo GitHub |
| `domain` | `None` → IP pubblico | Dominio per nginx |
| `port` | `None` → auto da 8000 | Porta interna |

### `list_deployments`

Lista `/home/ubuntu/deployments/` con stato systemd (o Docker) di ogni app.

### `stop_deployment` / `restart_deployment`

`systemctl stop/restart coreops-<nome>`.

### `run_claude_code` *(DISABILITATO)*

Invoca `claude --print "<task>"` in una directory. Da riattivare decommentando l'import in `agent.py` una volta che Claude Code CLI è installato e autenticato sulla VPS.

---

## Monitoring proattivo

Loop asincrono in `bot.py` che gira ogni **10 minuti** e invia alert Telegram se:

| Metrica | Soglia | Comando usato |
|---|---|---|
| Disco su `/` | > 85% | `df / \| tail -1 \| awk '{print $5}'` |
| RAM utilizzata | > 90% | `free \| grep Mem \| awk '{printf "%.0f", $3/$2*100}'` |
| Servizi systemd failed | qualsiasi | `systemctl list-units --state=failed` |

Soglie configurabili in `bot.py`:
```python
MONITOR_INTERVAL = 600  # secondi
DISK_THRESHOLD   = 85   # %
RAM_THRESHOLD    = 90   # %
```

---

## Sicurezza

- Il bot accetta messaggi **solo** dall'utente con Telegram ID `972282629` (filtro `filters.User`)
- L'OperatorAgent è istruito a chiedere conferma prima di `rm -rf`, stop di servizi critici, ecc.
- Le chiavi API non sono mai salvate in git — solo nel `.env` sulla VPS

---

## Gestione del bot sulla VPS

### Installazione come servizio systemd (primo setup)

```bash
# Copia il file di servizio
sudo cp /home/ubuntu/CoreOps/coreops.service /etc/systemd/system/

# Ricarica systemd e abilita il servizio all'avvio
sudo systemctl daemon-reload
sudo systemctl enable coreops

# Avvia il servizio
sudo systemctl start coreops
```

### Comandi di gestione

```bash
sudo systemctl status coreops     # stato corrente
sudo systemctl stop coreops       # ferma il bot
sudo systemctl restart coreops    # riavvia il bot
sudo systemctl disable coreops    # disabilita l'avvio automatico
```

### Log in tempo reale

```bash
tail -f /home/ubuntu/coreops.log
```

In alternativa tramite journald:

```bash
journalctl -u coreops -f
```

### Aggiornamento codice (da Mac)

```bash
# 1. Copia i file aggiornati sulla VPS
rsync -av --exclude='.venv' --exclude='__pycache__' --exclude='agno.db' --exclude='.env' \
  -e "ssh -i ~/Downloads/ssh-key-2026-04-25.key" \
  /percorso/locale/CoreOps/ ubuntu@92.4.221.220:/home/ubuntu/CoreOps/

# 2. Riavvia il bot tramite systemd
ssh -i ~/Downloads/ssh-key-2026-04-25.key ubuntu@92.4.221.220 \
  "sudo systemctl restart coreops"
```

### Installazione dipendenze (primo setup o dopo aggiornamento requirements)

```bash
cd /home/ubuntu/CoreOps
.venv/bin/pip install -r requirements.txt
```

---

## Dipendenze Python

```
python-telegram-bot==21.9   # interfaccia Telegram
python-dotenv==1.0.1        # caricamento .env
agno==2.6.4                 # framework agenti AI
openai==2.33.0              # client HTTP usato da agno per OpenRouter
sqlalchemy==2.0.49          # backend SQLite per la memoria di agno
httpx==0.28.1               # client HTTP asincrono
```

---

## Dashboard web

Backend FastAPI in `dashboard/`. Avviarlo con uvicorn dalla directory dashboard:

```bash
cd /home/ubuntu/CoreOps/dashboard
bash setup.sh   # installa dipendenze nel venv condiviso
cd /home/ubuntu/CoreOps
.venv/bin/uvicorn dashboard.main:app --host 127.0.0.1 --port 8000
```

### Nginx — setup (primo deploy)

```bash
# Copia la configurazione nginx
sudo cp /home/ubuntu/CoreOps/dashboard/nginx.conf /etc/nginx/sites-available/coreops-dashboard

# Abilita il sito
sudo ln -s /etc/nginx/sites-available/coreops-dashboard /etc/nginx/sites-enabled/coreops-dashboard

# Verifica e ricarica
sudo nginx -t && sudo nginx -s reload
```

Dopo ogni aggiornamento della configurazione:

```bash
sudo nginx -t && sudo nginx -s reload
```

### Frontend — build e deploy

```bash
cd /home/ubuntu/CoreOps/dashboard/frontend
npm install
npm run build   # genera build/ servito da nginx
```

### Autenticazione

- `GET /auth/login` → redirect a Google OAuth2
- `GET /auth/callback?code=...` → scambio token + creazione sessione → redirect a `DASHBOARD_URL?token=<jwt>`
- Il JWT va incluso nell'header `Authorization: Bearer <token>` su ogni richiesta API
- WebSocket: `wss://coreops.casapu.net/ws/feed?token=<jwt>`

### Primo accesso

Il primo utente che completa il login con Google diventa automaticamente **superadmin**.
Gli utenti successivi devono avere un invite attivo (inserito nel db `invites`) per la loro email.

### Endpoint API

| Metodo | Path | Descrizione |
|---|---|---|
| GET | `/health` | Health check (pubblico) |
| GET | `/api/metrics` | CPU, RAM, disco, uptime |
| GET | `/api/processes` | Top 20 processi per CPU% |
| DELETE | `/api/processes/{pid}` | Termina processo con SIGTERM |
| GET | `/api/deployments` | Lista app deployate (stato, porta, URL) |
| POST | `/api/deployments` | Deploy nuova app da GitHub URL |
| POST | `/api/deployments/{name}/stop` | Ferma app |
| POST | `/api/deployments/{name}/restart` | Riavvia app |
| GET | `/api/deployments/{name}/logs` | Log journald dell'app (ultimi 100 righe) |
| DELETE | `/api/deployments/{name}` | Elimina app (servizio + nginx + directory) |
| GET | `/api/agents/status` | Stato del processo bot |
| GET | `/api/agents/history` | Ultimi N messaggi da agno.db |
| WS | `/ws/feed` | Feed eventi real-time (auth via query param `token`) |

### Google OAuth — setup

1. Vai su [Google Cloud Console](https://console.cloud.google.com/) → Credenziali → Crea credenziali OAuth 2.0
2. Authorized redirect URIs: `https://coreops.casapu.net/auth/callback`
3. Copia Client ID e Client Secret nel `.env`

---

## Deploy

### Primo setup sulla VPS

```bash
# Clona il repo
cd /home/ubuntu
git clone https://github.com/alex-casapu/CoreOps.git
cd CoreOps

# Crea il virtualenv e installa le dipendenze
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r dashboard/requirements.txt

# Crea il file .env con i secrets (vedi sezione Variabili d'ambiente)
cp .env.example .env
nano .env

# ── Regola sudoers (OBBLIGATORIA — eseguire una sola volta) ──────────────────
# Il processo uvicorn gira come utente ubuntu senza TTY.
# Senza questa regola, le chiamate sudo da subprocess falliscono silenziosamente
# perché non c'è un terminale per inserire la password.
printf 'ubuntu ALL=(ALL) NOPASSWD: /usr/bin/systemctl, /usr/sbin/nginx, /bin/cp, /bin/rm, /bin/ln, /usr/bin/tee\n' \
    | sudo tee /etc/sudoers.d/coreops-deploy > /dev/null
sudo chmod 0440 /etc/sudoers.d/coreops-deploy

# Installa il servizio systemd del bot
sudo cp coreops.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable coreops
sudo systemctl start coreops

# Installa nginx per la dashboard
sudo cp dashboard/nginx.conf /etc/nginx/sites-available/coreops-dashboard
sudo ln -s /etc/nginx/sites-available/coreops-dashboard /etc/nginx/sites-enabled/coreops-dashboard
sudo nginx -t && sudo nginx -s reload
```

> **Nota sudoers:** `deploy.sh` verifica automaticamente la presenza del file `/etc/sudoers.d/coreops-deploy` e lo crea se mancante. Non è necessario eseguirlo a mano se si usa `bash deploy.sh` per il primo setup.

### Aggiornamenti successivi — deploy.sh

Per ogni aggiornamento, basta eseguire lo script dalla directory del progetto:

```bash
cd /home/ubuntu/CoreOps
bash deploy.sh
```

Lo script esegue in sequenza:
1. `git pull` — scarica le ultime modifiche
2. `pip install` — solo se `requirements.txt` o `dashboard/requirements.txt` sono cambiati (hash SHA-256)
3. `npm run build` — compila il frontend SvelteKit
4. Copia i file statici in `/var/www/coreops/` e aggiorna i permessi
5. `systemctl restart coreops coreops-dashboard` — riavvia i servizi
6. Stampa il riepilogo dello stato di tutti i servizi

### Flusso di lavoro consigliato (da Mac)

```bash
# 1. Apporta le modifiche in locale

# 2. Committa e pusha su GitHub
git add -p                        # aggiungi interattivamente solo le modifiche volute
git commit -m "feat: descrizione"
git push origin main

# 3. Deploya sulla VPS
ssh -i ~/Downloads/ssh-key-2026-04-25.key ubuntu@92.4.221.220 \
  "cd /home/ubuntu/CoreOps && bash deploy.sh"
```

---

## Esempi di utilizzo

| Messaggio | Router | Agente | Tool invocato |
|---|---|---|---|
| "stato della vps" | OBSERVER | ObserverAgent | `get_system_status` |
| "quali servizi sono attivi?" | OBSERVER | ObserverAgent | `list_services` |
| "ultimi log di nginx" | OBSERVER | ObserverAgent | `get_logs("nginx")` |
| "che porte sono aperte?" | OBSERVER | ObserverAgent | `get_open_ports` |
| "quali app hai deployato?" | OBSERVER | ObserverAgent | `list_deployments` |
| "deploya https://github.com/user/app" | OPERATOR | OperatorAgent | `deploy_repo` |
| "riavvia myapp" | OPERATOR | OperatorAgent | `restart_deployment` |
| "ferma myapp" | OPERATOR | OperatorAgent | `stop_deployment` |
| "quanta ram uso?" | OBSERVER | ObserverAgent | `run_shell("free -h")` — *nota: run_shell è solo su Operator; per questa query l'Observer usa get_system_status* |
| "crea una cartella in /tmp" | OPERATOR | OperatorAgent | `run_shell("mkdir /tmp/test")` |
