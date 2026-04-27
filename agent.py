from agno.agent import Agent
from agno.db.sqlite import SqliteDb
from agno.models.openrouter import OpenRouter

from tools.shell import run_shell
from tools.system import get_system_status, list_services, get_logs, get_open_ports
from tools.deploy import deploy_repo, list_deployments, stop_deployment, restart_deployment
from tools.claude_code import run_claude_code

db = SqliteDb(db_file="agno.db")

SYSTEM_PROMPT = """Sei CoreOps, un agente AI che controlla una VPS Ubuntu di Oracle per il suo proprietario.

Capacità:
- Eseguire comandi bash sulla VPS (run_shell)
- Monitorare CPU, RAM, disco, servizi (get_system_status, list_services, get_logs, get_open_ports)
- Fare il deploy di applicazioni da GitHub (deploy_repo, list_deployments, stop_deployment, restart_deployment)
- Delegare task di coding complessi a Claude Code CLI (run_claude_code)

Regole operative:
- Rispondi sempre in italiano, conciso e tecnico
- Prima di eseguire operazioni distruttive (rm -rf, stop servizi critici, drop database) chiedi sempre conferma
- Usa get_system_status come check iniziale se l'utente segnala problemi generici
- Directory principale: /home/ubuntu | Deploy in: /home/ubuntu/deployments
- I servizi deployati si chiamano coreops-<nome-repo>"""

# Parole chiave che indicano un task complesso → usa Sonnet
_SONNET_KEYWORDS = {
    "deploy", "installa", "metti online", "pubblica", "fix", "correggi",
    "debug", "risolvi", "analizza", "configura", "nginx", "docker",
    "github", "repo", "build", "claude", "problema", "errore", "crash",
    "sistema", "crea servizio", "aggiorna", "migra",
}

_ALL_TOOLS = [
    run_shell,
    get_system_status,
    list_services,
    get_logs,
    get_open_ports,
    deploy_repo,
    list_deployments,
    stop_deployment,
    restart_deployment,
    run_claude_code,
]

# Cache: "user_id:model_id" → Agent
_agents: dict[str, Agent] = {}


def _select_model(text: str) -> str:
    """Haiku per query semplici, Sonnet per operazioni complesse."""
    if any(kw in text.lower() for kw in _SONNET_KEYWORDS):
        return "anthropic/claude-sonnet-4-5"
    return "anthropic/claude-haiku-3-5"


def _get_agent(user_id: int, model_id: str) -> Agent:
    key = f"{user_id}:{model_id}"
    if key not in _agents:
        _agents[key] = Agent(
            model=OpenRouter(id=model_id),
            db=db,
            session_id=str(user_id),
            add_history_to_context=True,
            update_memory_on_run=True,
            tools=_ALL_TOOLS,
            instructions=SYSTEM_PROMPT,
            show_tool_calls=False,
            markdown=True,
        )
    return _agents[key]


async def process_message(user_id: int, text: str) -> str:
    model_id = _select_model(text)
    run = await _get_agent(user_id, model_id).arun(text)
    content = run.content
    if isinstance(content, list):
        return " ".join(block.text for block in content if hasattr(block, "text"))
    return str(content) if content else "Nessuna risposta."
