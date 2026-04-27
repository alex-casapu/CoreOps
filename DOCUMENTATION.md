# CoreOps — Documentazione

CoreOps è un agente AI accessibile via Telegram che controlla una VPS Ubuntu di Oracle.
Riceve messaggi in linguaggio naturale, li elabora con un LLM, e può eseguire operazioni reali sul server: comandi shell, deploy di applicazioni, lettura di log, e molto altro.

---

## Architettura generale

```
Telegram
  └── bot.py                  riceve e invia messaggi, gestisce il monitoring
        └── agent.py          seleziona il modello AI, orchestra i tool
              ├── tools/shell.py        esecuzione comandi bash
              ├── tools/system.py       stato VPS (CPU, RAM, disco, servizi)
              ├── tools/deploy.py       auto-deploy da GitHub
              └── tools/claude_code.py  delega task di coding a Claude Code CLI
```

Il bot gira **direttamente sulla VPS**, quindi tutti i tool eseguono comandi in locale sulla macchina.

---

## Flusso di una richiesta

1. L'utente scrive un messaggio su Telegram
2. `bot.py` riceve il messaggio e verifica che provenga dall'utente autorizzato (OWNER_ID)
3. Passa il testo a `agent.py → process_message()`
4. `agent.py` analizza il testo e sceglie il modello AI (vedi sezione Model Routing)
5. L'agente ragiona sul messaggio e decide quali tool invocare
6. I tool eseguono le operazioni reali sulla VPS e restituiscono l'output
7. L'agente formula la risposta finale in linguaggio naturale
8. `bot.py` invia la risposta a Telegram (spezzandola se supera 4000 caratteri)

---

## File e struttura

```
CoreOps/
├── bot.py                  Entry point — Telegram bot + monitoring proattivo
├── agent.py                Configurazione agente, model routing, tool registry
├── tools/
│   ├── shell.py            Tool: esecuzione comandi bash
│   ├── system.py           Tool: monitoraggio risorse VPS
│   ├── deploy.py           Tool: deploy applicazioni da GitHub
│   └── claude_code.py      Tool: invocazione Claude Code CLI
├── requirements.txt        Dipendenze Python
├── .env                    Variabili d'ambiente (non in git)
└── .env.example            Template variabili d'ambiente
```

### Percorsi importanti sulla VPS

| Percorso | Contenuto |
|---|---|
| `/home/ubuntu/CoreOps/` | Directory del progetto |
| `/home/ubuntu/deployments/` | Applicazioni deployate da CoreOps |
| `/home/ubuntu/coreops.log` | Log del bot in tempo reale |
| `/etc/systemd/system/coreops-*.service` | Servizi systemd delle app deployate |
| `/etc/nginx/sites-available/coreops-*` | Configurazioni nginx delle app deployate |

---

## Variabili d'ambiente (`.env`)

| Variabile | Descrizione |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token del bot ottenuto da @BotFather |
| `OPENROUTER_API_KEY` | Chiave API di OpenRouter per accedere ai modelli AI |

---

## Model Routing

Per ottimizzare i costi, CoreOps usa due modelli diversi a seconda della complessità della richiesta.

| Tipo di richiesta | Modello usato | Costo |
|---|---|---|
| Query semplici (stato, info, domande) | `openai/gpt-4o-mini` | basso |
| Operazioni complesse (deploy, debug, fix) | `anthropic/claude-3.5-sonnet` | medio |

Il routing avviene tramite keyword matching sul testo del messaggio. Se il messaggio contiene parole come `deploy`, `installa`, `fix`, `debug`, `errore`, `github`, `nginx`, `docker`, ecc., viene usato Sonnet. Altrimenti gpt-4o-mini.

Entrambi i modelli condividono la stessa cronologia della conversazione (stesso `session_id` nel database SQLite), quindi il contesto non si perde passando da uno all'altro.

---

## Memoria e cronologia

La cronologia della conversazione è salvata in un database SQLite (`agno.db`) tramite il framework Agno.

- Ogni utente ha una sessione identificata dal suo Telegram user ID
- La cronologia viene inclusa automaticamente nel contesto di ogni nuova richiesta (`add_history_to_context=True`)
- La memoria viene aggiornata dopo ogni risposta (`update_memory_on_run=True`)
- Il database persiste tra i riavvii del bot

---

## Tool disponibili

### `run_shell` — Esecuzione comandi bash

Esegue qualsiasi comando bash sulla VPS e restituisce stdout + stderr con exit code.

- **Timeout default:** 60 secondi (configurabile per operazioni lunghe)
- **Directory default:** `/home/ubuntu`
- Supporta pipe, `&&`, redirect e qualsiasi sintassi bash

### `get_system_status` — Stato VPS

Restituisce un riepilogo di: uptime, load average, CPU%, RAM usata/totale, spazio disco su `/`.

### `list_services` — Lista servizi

Elenca i servizi systemd in esecuzione e quelli in stato `failed`.

### `get_logs` — Log di un servizio

Legge gli ultimi N righe di log di un servizio systemd tramite `journalctl`.

- **Parametri:** `service_name`, `lines` (default 50)
- Funziona con qualsiasi servizio systemd, inclusi quelli deployati da CoreOps (`coreops-<nome>`)

### `get_open_ports` — Porte in ascolto

Mostra le porte TCP aperte sulla VPS con i processi associati (tramite `ss -tlnp`).

### `deploy_repo` — Auto-deploy da GitHub

Il tool più complesso. Clona una repo GitHub e la mette online configurando automaticamente systemd e nginx.

**Flusso del deploy:**

```
URL GitHub
  → git clone (o git pull se già esiste)
  → rilevamento stack automatico:
      Dockerfile       → Docker
      requirements.txt → Python (FastAPI/Flask/altro)
      package.json     → Node.js
      nessuno dei sopra → Static (file HTML/CSS/JS)
  → setup dipendenze (pip install / npm install / docker build)
  → creazione servizio systemd (coreops-<nome>.service)
  → creazione config nginx con reverse proxy
  → reload nginx
  → restituzione URL di accesso
```

**Rilevamento entry point Python:**
Cerca nell'ordine: `main.py`, `app.py`, `server.py`, `wsgi.py`. Se il file contiene riferimenti a FastAPI o uvicorn, usa uvicorn come server. Altrimenti esegue direttamente con Python.

**Naming convention:**
- Servizio systemd: `coreops-<nome-repo>.service`
- Config nginx: `/etc/nginx/sites-available/coreops-<nome-repo>`
- Directory repo: `/home/ubuntu/deployments/<nome-repo>/`

**Parametri:**

| Parametro | Tipo | Default | Descrizione |
|---|---|---|---|
| `github_url` | string | obbligatorio | URL della repo (es. `https://github.com/user/myapp`) |
| `domain` | string | None | Dominio per nginx. Se None, usa l'IP pubblico della VPS |
| `port` | int | None | Porta interna. Se None, trova automaticamente una porta libera da 8000 in su |

### `list_deployments` — Lista deploy attivi

Elenca tutte le applicazioni in `/home/ubuntu/deployments/` con il loro stato systemd o Docker.

### `stop_deployment` / `restart_deployment` — Gestione servizi

Fermano o riavviano un'applicazione deployata tramite systemd.

### `run_claude_code` — Delega a Claude Code CLI

Invoca la CLI di Claude Code (`claude --print "<task>"`) in una directory specificata.
Utile per task che richiedono ragionamento sul codice: fix bug, aggiunta feature, refactoring, spiegazione di codice complesso.

- **Timeout:** 5 minuti
- **Prerequisito:** Claude Code installato sulla VPS (`npm install -g @anthropic-ai/claude-code`) e autenticato

---

## Monitoring proattivo

Un task asincrono in background (`_monitor_vps`) controlla ogni **10 minuti**:

| Controllo | Soglia | Azione |
|---|---|---|
| Spazio disco su `/` | > 85% | Invia alert su Telegram |
| RAM utilizzata | > 90% | Invia alert su Telegram |
| Servizi systemd in `failed` | qualsiasi | Invia alert con i nomi dei servizi |

Le soglie sono configurabili direttamente in `bot.py`:

```python
MONITOR_INTERVAL = 600  # secondi (10 minuti)
DISK_THRESHOLD = 85     # percentuale
RAM_THRESHOLD = 90      # percentuale
```

---

## Sicurezza

- **Accesso esclusivo:** il bot accetta messaggi solo dall'utente con ID Telegram `972282629`. Tutti gli altri messaggi vengono silenziosamente ignorati.
- **Operazioni distruttive:** il system prompt istruisce l'agente a chiedere sempre conferma prima di eseguire operazioni irreversibili (rm -rf, stop di servizi critici, ecc.)
- **Chiavi API:** mai salvate in git, solo nel file `.env` sulla VPS

---

## Avvio e gestione

### Avvio manuale (sviluppo)

```bash
cd /home/ubuntu/CoreOps
source .venv/bin/activate
python bot.py
```

I log vengono stampati su stdout.

### Avvio in background (produzione temporanea)

```bash
cd /home/ubuntu/CoreOps
nohup .venv/bin/python bot.py > /home/ubuntu/coreops.log 2>&1 &
```

### Lettura log

```bash
tail -f /home/ubuntu/coreops.log
```

### Stop

```bash
pgrep -f 'python bot.py'   # trova il PID
kill <PID>
```

### Aggiornamento del codice

```bash
# Sulla VPS
cd /home/ubuntu/CoreOps
git pull
kill <PID-del-bot>
nohup .venv/bin/python bot.py > /home/ubuntu/coreops.log 2>&1 &
```

---

## Esempi di utilizzo

| Messaggio Telegram | Cosa fa CoreOps |
|---|---|
| "stato della vps" | Chiama `get_system_status`, risponde con CPU/RAM/disco/uptime |
| "quali servizi sono attivi?" | Chiama `list_services`, elenca i servizi running e failed |
| "mostrami gli ultimi log di nginx" | Chiama `get_logs("nginx", 50)` |
| "su che porte stanno girando le app?" | Chiama `get_open_ports` |
| "deploya https://github.com/user/myapp" | Chiama `deploy_repo`, clona, configura e mette online |
| "riavvia myapp" | Chiama `restart_deployment("myapp")` |
| "c'è un bug in /home/ubuntu/deployments/myapp, fixalo" | Chiama `run_claude_code` con la descrizione del problema |
| "quanta ram uso?" | Chiama `run_shell("free -h")` |

---

## Dipendenze Python

```
python-telegram-bot==21.9   # interfaccia Telegram
agno                        # framework agenti AI
python-dotenv               # gestione variabili d'ambiente
sqlalchemy                  # backend SQLite per la memoria di agno
openai                      # client HTTP usato da agno per OpenRouter
```
