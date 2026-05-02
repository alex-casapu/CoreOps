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
├── tools/
│   ├── shell.py            Tool: esecuzione comandi bash
│   ├── system.py           Tool: stato VPS (CPU, RAM, disco, servizi, log, porte)
│   ├── deploy.py           Tool: auto-deploy da GitHub (Python/Node/Docker/static)
│   └── claude_code.py      Tool: Claude Code CLI (DISABILITATO — da riattivare)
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

### Avvio in background

```bash
cd /home/ubuntu/CoreOps
nohup .venv/bin/python bot.py > /home/ubuntu/coreops.log 2>&1 &
```

### Log in tempo reale

```bash
tail -f /home/ubuntu/coreops.log
```

### Stop

```bash
pgrep -f 'bot.py'      # trova PID
kill <PID>
```

### Aggiornamento codice (da Mac)

```bash
# 1. Copia i file aggiornati sulla VPS
rsync -av --exclude='.venv' --exclude='__pycache__' --exclude='agno.db' --exclude='.env' \
  -e "ssh -i ~/Downloads/ssh-key-2026-04-25.key" \
  /percorso/locale/CoreOps/ ubuntu@92.4.221.220:/home/ubuntu/CoreOps/

# 2. Riavvia il bot
ssh -i ~/Downloads/ssh-key-2026-04-25.key ubuntu@92.4.221.220 \
  "kill \$(pgrep -f 'bot.py'); sleep 1; cd /home/ubuntu/CoreOps && nohup .venv/bin/python bot.py > /home/ubuntu/coreops.log 2>&1 &"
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
