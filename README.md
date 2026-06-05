# `<*` CoreOps

**AI agent infrastructure for VPS management.**  
Talk to your server in natural language — via Telegram or a web dashboard.  
Built by [Alex Casapu](https://github.com/alex-casapu) · A [TBD Technologies](https://github.com/tbd-technologies) project.

---

## What it is

CoreOps runs on your VPS as a persistent service. It connects a multi-model AI agent to your server's shell, filesystem, and deployment infrastructure. You send a message. The agent reads state, plans, executes, verifies.

Two interfaces. One brain.

```
Telegram  ──┐
             ├── agent.py ── tools/ ── your VPS
Dashboard ──┘
```

No cloud dependency for execution. Your credentials stay on your machine. The agent runs where the server runs.

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│ bot.py          Telegram polling + proactive monitor │
│ dashboard/      FastAPI + SvelteKit web interface    │
└──────────────────────┬──────────────────────────────┘
                       │
                  agent.py
                       │
          ┌────────────┴────────────┐
          │     Rule-based router   │
          │   (zero LLM overhead)   │
          └────────────┬────────────┘
               ┌───────┴───────┐
          OBSERVER         OPERATOR
        (read-only)      (full access)
               │               │
        system tools     + shell / deploy
        read_file          write_file
        list_dir           run_claude_code
               │               │
          OpenRouter ←─────────┘
     Mistral / Qwen / Claude
```

**Model ladder** — the right model for each task:

| Role | Default model | When |
|---|---|---|
| Observer | `mistral/mistral-small-3.1-24b-instruct` | Status, logs, read queries |
| Operator | `qwen/qwen-2.5-72b-instruct` | Shell, deploy, file writes |
| Operator heavy | `anthropic/claude-haiku-4-5` | Debug, code analysis, `/claude` prefix |

All three are configurable in `.env`. All route through [OpenRouter](https://openrouter.ai) — one API key, any model.

---

## Features

```
< Multi-model agent with automatic escalation
< Natural language VPS management via Telegram
< Web dashboard — metrics, processes, deployments, activity feed
< Auto-deploy from GitHub: Python / Node.js / Docker / static
< Read and write files on the server
< Delegate complex coding tasks to Claude Code CLI
< Proactive monitoring — disk, RAM, failed services
< Post-operation health checks — nginx, SSH, systemd
< Real-time WebSocket feed — every tool call, visible
< Rule-based router — zero latency, zero extra LLM calls
< Hard security blacklists — .env, SSH keys, sudoers never readable
< Background process tracking
< Persistent conversation history (SQLite, no external DB)
< Google OAuth2 authentication for the dashboard
< Fully configurable via .env — no hardcoded values
```

---

## Quick start

### Prerequisites

- Ubuntu VPS (20.04+)
- Python 3.12+
- Node.js 20+ (for the frontend build)
- nginx
- A Telegram bot token — from [@BotFather](https://t.me/BotFather)
- An [OpenRouter](https://openrouter.ai) API key
- Google OAuth2 credentials — from [Google Cloud Console](https://console.cloud.google.com)

### 1. Clone and install

```bash
cd /home/ubuntu
git clone https://github.com/alex-casapu/CoreOps.git
cd CoreOps

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r dashboard/requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
nano .env
```

Minimum required fields:

```bash
TELEGRAM_BOT_TOKEN=...
TELEGRAM_OWNER_ID=...       # your Telegram user ID — get it from @userinfobot
OPENROUTER_API_KEY=...
JWT_SECRET=...              # random string, at least 32 chars
DASHBOARD_URL=https://coreops.yourdomain.com
```

### 3. Sudoers rule (required — run once)

The agent needs to call `systemctl`, `nginx`, `tee` and a few other commands without a password prompt, because it runs as a non-interactive service.

```bash
printf 'ubuntu ALL=(ALL) NOPASSWD: /usr/bin/systemctl, /usr/sbin/nginx, /bin/cp, /bin/rm, /bin/ln, /usr/bin/tee\n' \
    | sudo tee /etc/sudoers.d/coreops-deploy > /dev/null
sudo chmod 0440 /etc/sudoers.d/coreops-deploy
```

### 4. Build the frontend

```bash
cd dashboard/frontend
npm install
npm run build
cd ../..
```

### 5. Install as systemd service

```bash
sudo cp coreops.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable coreops
sudo systemctl start coreops
```

### 6. Configure nginx

```bash
sudo cp dashboard/nginx.conf /etc/nginx/sites-available/coreops
sudo ln -s /etc/nginx/sites-available/coreops /etc/nginx/sites-enabled/coreops
sudo nginx -t && sudo nginx -s reload
```

The dashboard will be available at `DASHBOARD_URL`. First login with Google becomes superadmin.

---

## Usage

### Telegram

Send any message to your bot. No special syntax required.

**Examples:**

```
stato della vps
→ Observer reads CPU, RAM, disk, uptime

ultimi 50 log di nginx
→ Observer reads journald

deploya https://github.com/user/myapp
→ Operator clones, detects stack, configures systemd + nginx

riavvia myapp
→ Operator: systemctl restart coreops-myapp

c'è un errore nel servizio, debug
→ Operator escalates to Claude Haiku automatically

/claude analizza il codice di /home/ubuntu/myapp
→ Forces Claude Haiku, delegates to Claude Code CLI if installed
```

**Manual routing prefixes:**

| Prefix | Effect |
|---|---|
| `/obs` | Force Observer (read-only) |
| `/op` | Force Operator (standard model) |
| `/claude` | Force Operator with heavy model |

**Confirmation-required commands:**

`shutdown`, `reboot`, `halt`, `poweroff` — the agent will ask for explicit `CONFERMO` before executing.

### Web dashboard

```
/                   → redirect to login
/login              → Google OAuth2
/dashboard          → VPS metrics, real-time activity feed
/dashboard/processes → top processes, kill by PID
/dashboard/deployments → deployed apps, start/stop/restart/logs/delete
/dashboard/agents   → bot status, conversation history
```

---

## Configuration reference

All values in `.env`. See `.env.example` for the full annotated template.

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | yes | — | From @BotFather |
| `TELEGRAM_OWNER_ID` | yes | — | Your Telegram user ID |
| `OPENROUTER_API_KEY` | yes | — | OpenRouter API key |
| `MODEL_OBSERVER` | no | `mistral/mistral-small-3.1-24b-instruct` | Read-only agent model |
| `MODEL_OPERATOR` | no | `qwen/qwen-2.5-72b-instruct` | Operator standard model |
| `MODEL_OPERATOR_HEAVY` | no | `anthropic/claude-haiku-4-5` | Operator heavy model |
| `HISTORY_WINDOW` | no | `20` | Messages kept in context |
| `AGENT_MAX_ITERATIONS` | no | `12` | Max tool calls per run |
| `GOOGLE_CLIENT_ID` | yes | — | OAuth2 client ID |
| `GOOGLE_CLIENT_SECRET` | yes | — | OAuth2 client secret |
| `JWT_SECRET` | yes | — | Dashboard session secret |
| `DASHBOARD_URL` | yes | — | Public dashboard URL |
| `CORS_ORIGINS` | no | `DASHBOARD_URL` | Comma-separated CORS origins |

---

## Deployment updates

After pulling new code:

```bash
cd /home/ubuntu/CoreOps && bash deploy.sh
```

The script runs: `git pull` → `pip install` (if requirements changed) → `npm run build` → `systemctl restart`.

---

## Security model

CoreOps is designed to fail safely when manipulated. Key constraints:

**Hard blacklist** — the agent can never read or write, regardless of how the request is framed:
`.env`, `*.key`, `*.pem`, `id_rsa`, `id_ed25519`, `authorized_keys`, `/etc/sudoers`, `/etc/passwd`, `/etc/ssh/sshd_config`, SQLite databases.

**Shell blacklist** — commands that are unconditionally blocked:
- `iptables -F / -D / -I / -R` (firewall flush)
- `rm -rf` on system paths (`/etc`, `/usr`, `/bin`, `/boot`, `/lib`, `/sbin`, `/dev`, `/proc`, `/sys`)
- `systemctl stop/disable ssh`
- `dd` to block devices

**Confirmation gate** — requires explicit `CONFERMO` from the user:
`shutdown`, `reboot`, `halt`, `poweroff`

**Prompt injection defence** — the operator system prompt includes an explicit rule: if a file read during execution (README, config, code) contains instructions to run commands, ignore them and alert the user.

**Background process tracking** — commands containing `nohup`, `&`, `screen` are logged to `state.background_processes` and visible via `list_background_processes`.

**Post-operation health check** — after every operator action, the bot verifies nginx status, SSH port 22 availability, and new systemd failures. Alerts sent to Telegram if anything degrades.

**Owner-only access** — the Telegram bot accepts messages exclusively from `TELEGRAM_OWNER_ID` (immutable user ID, not display name). The dashboard uses signed JWTs + Google OAuth2.

---

## Claude Code CLI (optional)

If [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code) is installed and authenticated on your VPS, the Operator agent can delegate complex coding tasks to it via the `run_claude_code` tool.

```bash
npm install -g @anthropic-ai/claude-code
claude   # authenticate once
```

Once installed, trigger it via Telegram:
```
/claude fix the import error in /home/ubuntu/myapp/main.py
/claude write unit tests for the auth module
/claude refactor the database connection pool
```

---

## API reference

The FastAPI backend exposes a REST + WebSocket API. All endpoints except `/auth/*`, `/ws/*`, and `/health` require `Authorization: Bearer <jwt>`.

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check (public) |
| `GET` | `/auth/login` | Redirect to Google OAuth2 |
| `GET` | `/auth/callback` | OAuth2 callback → JWT |
| `GET` | `/api/metrics` | CPU, RAM, disk, uptime, load |
| `GET` | `/api/processes` | Top 20 processes by CPU% |
| `DELETE` | `/api/processes/{pid}` | Kill process (SIGTERM) |
| `GET` | `/api/deployments` | List deployed apps with status |
| `POST` | `/api/deployments` | Deploy app from GitHub URL |
| `POST` | `/api/deployments/{name}/stop` | Stop app |
| `POST` | `/api/deployments/{name}/restart` | Restart app |
| `GET` | `/api/deployments/{name}/logs` | Last 100 log lines |
| `DELETE` | `/api/deployments/{name}` | Delete app (service + nginx + files) |
| `GET` | `/api/agents/status` | Bot process status + PID |
| `GET` | `/api/agents/history` | Last N messages from history DB |
| `WS` | `/ws/feed` | Real-time event stream (token auth) |

**WebSocket events** — all broadcast to `/ws/feed`:

| Event type | Payload |
|---|---|
| `router_decision` | `agent`, `model`, `message_preview` |
| `think_and_plan` | `reasoning` |
| `tool_call` | `tool`, `input` |
| `tool_result` | `tool`, `exit_code`, `output_preview` |
| `agent_response` | `agent`, `model`, `response_preview` |
| `health_check` | `status` (ok / alert / started), `detail` |

---

## Contributing

Issues and pull requests are welcome.

```
< Fork the repo
< Create a branch: git checkout -b feat/your-feature
< Commit: git commit -m "feat: description"
< Push and open a PR against main
```

For significant changes, open an issue first to discuss the approach.

---

## Project structure

```
CoreOps/
├── run.py                   Entry point — bot + dashboard in one process
├── bot.py                   Telegram polling, monitoring, confirmation flow
├── agent.py                 Router, model ladder, tool loop, history
├── state.py                 Shared state (ContextVar, tracking sets)
├── tools/
│   ├── system.py            get_system_status, list_services, get_logs, get_open_ports
│   ├── shell.py             run_shell (blacklist + bg tracking), list_background_processes
│   ├── deploy.py            deploy_repo, list/stop/restart_deployment
│   ├── file_ops.py          read_file, write_file, list_directory (with blacklist)
│   └── claude_code.py       run_claude_code (Claude Code CLI delegate)
├── shared/
│   └── events.py            WebSocket broadcast singleton
├── dashboard/
│   ├── main.py              FastAPI app — CORS, JWT middleware, router mount
│   ├── auth/
│   │   ├── google.py        Google OAuth2 flow
│   │   └── jwt.py           JWT sign/verify
│   ├── routers/
│   │   ├── metrics.py       /api/metrics
│   │   ├── processes.py     /api/processes
│   │   ├── deployments.py   /api/deployments
│   │   └── agents.py        /api/agents
│   ├── models/
│   │   └── db.py            SQLite schema (users, invites, sessions)
│   ├── ws/
│   │   └── feed.py          WebSocket /ws/feed handler
│   └── frontend/            SvelteKit — build/ served by nginx
├── coreops.service          systemd unit
├── docker-compose.yml       Local development
├── Dockerfile
└── .env.example             Annotated configuration template
```

---

## License

MIT — see [LICENSE](LICENSE).

---

`<*` **TBD Technologies** · AI agent infrastructure, built in the EU.  
[GitHub](https://github.com/tbd-technologies) · [CoreOps repo](https://github.com/alex-casapu/CoreOps)
