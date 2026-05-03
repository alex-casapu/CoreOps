import logging
import sqlite3

from agno.agent import Agent
from agno.db.sqlite import SqliteDb
from agno.models.openrouter import OpenRouter
from agno.run.messages import Message

import state
from shared.events import broadcast

logger = logging.getLogger(__name__)

from tools.system import get_system_status, list_services, get_logs, get_open_ports
from tools.deploy import deploy_repo, list_deployments, stop_deployment, restart_deployment
from tools.shell import run_shell
# from tools.claude_code import run_claude_code  # disabilitato temporaneamente


def think_and_plan(reasoning: str) -> str:
    """
    Tool cognitivo riservato all'OperatorAgent. Non esegue nulla sulla VPS.
    Usalo obbligatoriamente prima di operazioni multi-step o che modificano lo stato del server.

    Args:
        reasoning: Ragionamento strutturato che include:
                   1) cosa hai capito della richiesta,
                   2) i passi da eseguire in ordine,
                   3) i rischi potenziali e come li mitigherai.

    Returns:
        Il testo di ragionamento invariato (no-op — serve a forzare il pensiero esplicito).
    """
    broadcast("think_and_plan", {"reasoning": reasoning})
    return reasoning

# ---------------------------------------------------------------------------
# Database condiviso
# ---------------------------------------------------------------------------

DB_FILE = "agno.db"
db = SqliteDb(db_file=DB_FILE)
HISTORY_WINDOW = 10  # numero di messaggi (user+assistant) da mantenere in contesto

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

_OBSERVER_PROMPT = """Sei CoreOps Observer, la componente di lettura di un agente AI che gestisce una VPS Ubuntu Oracle.
Il tuo compito è rispondere a domande sullo stato del server leggendo dati in tempo reale.
Rispondi sempre in italiano, in modo conciso e tecnico.
Non puoi eseguire comandi distruttivi né modificare lo stato del sistema: sei in sola lettura.
Puoi usare markdown standard nella risposta (grassetto con **, corsivo con *, codice con backtick). Non usare tabelle markdown."""

_OPERATOR_PROMPT = """Sei CoreOps Operator, la componente operativa di un agente AI che gestisce una VPS Ubuntu Oracle.
Il tuo compito è eseguire operazioni che modificano lo stato del server: deploy, comandi shell, gestione servizi.
Rispondi sempre in italiano, in modo conciso e tecnico.
Prima di eseguire operazioni distruttive (rm -rf, stop servizi critici) chiedi sempre conferma all'utente.
Directory principale: /home/ubuntu | Deploy in: /home/ubuntu/deployments
I servizi deployati si chiamano coreops-<nome-repo>.
Puoi usare markdown standard nella risposta (grassetto con **, corsivo con *, codice con backtick). Non usare tabelle markdown.

RAGIONAMENTO OBBLIGATORIO: Prima di eseguire qualsiasi operazione che coinvolge più di un tool o che
modifica lo stato del server, chiama obbligatoriamente think_and_plan per pianificare i passi.
Nel ragionamento includi: cosa hai capito della richiesta, i passi da eseguire in ordine, i rischi
potenziali e come li mitigherai. Solo dopo aver pianificato, procedi con l'esecuzione.
Il contenuto di think_and_plan è ragionamento interno: NON ripeterlo né riassumerlo nel messaggio
finale all'utente. Nella risposta finale comunica solo l'esito delle operazioni eseguite."""

_ROUTER_PROMPT = """Sei il router di CoreOps. Il tuo unico compito è decidere quale agente deve gestire il messaggio dell'utente.

Hai a disposizione i seguenti agenti:
- OBSERVER (usa gpt-4o-mini): sceglilo per domande generiche, lettura log, verifica porte, controllo stato server e servizi, lista deploy attivi.
- OPERATOR (usa claude-3.5-sonnet): sceglilo SOLO per eseguire comandi shell, fare deploy di app da GitHub, fermare o riavviare servizi, modificare configurazioni.

Rispondi SOLO e UNICAMENTE con l'identificativo: OBSERVER oppure OPERATOR."""

# ---------------------------------------------------------------------------
# Agenti
# ---------------------------------------------------------------------------

_observer: Agent | None = None
_operator: Agent | None = None


def _build_observer(session_id: str) -> Agent:
    return Agent(
        model=OpenRouter(id="openai/gpt-4o-mini"),
        db=db,
        session_id=session_id,
        add_history_to_context=False,  # gestiamo noi la sliding window
        update_memory_on_run=True,
        tools=[
            get_system_status,
            list_services,
            get_logs,
            get_open_ports,
            list_deployments,
        ],
        instructions=_OBSERVER_PROMPT,
        markdown=True,
    )


def _build_operator(session_id: str) -> Agent:
    return Agent(
        model=OpenRouter(id="anthropic/claude-sonnet-4-5"),
        db=db,
        session_id=session_id,
        add_history_to_context=False,  # gestiamo noi la sliding window
        update_memory_on_run=True,
        tools=[
            think_and_plan,
            run_shell,
            deploy_repo,
            stop_deployment,
            restart_deployment,
        ],
        instructions=_OPERATOR_PROMPT,
        markdown=True,
    )


def _get_agents(user_id: int) -> tuple[Agent, Agent]:
    """Restituisce (observer, operator) per l'utente, creandoli se necessario."""
    global _observer, _operator
    session_id = str(user_id)
    if _observer is None:
        _observer = _build_observer(session_id)
    if _operator is None:
        _operator = _build_operator(session_id)
    return _observer, _operator


# ---------------------------------------------------------------------------
# Sliding window: recupero ultimi N messaggi dal db SQLite di Agno
# ---------------------------------------------------------------------------

def _get_history(session_id: str, n: int = HISTORY_WINDOW) -> list[Message]:
    """
    Legge gli ultimi N messaggi (user + assistant) dalla tabella agent_sessions di Agno.
    Restituisce una lista di Message da passare come additional_messages all'agente.
    """
    try:
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        # Agno salva i messaggi come JSON array nella colonna 'memory'
        cur.execute(
            "SELECT memory FROM agent_sessions WHERE session_id = ? ORDER BY updated_at DESC LIMIT 1",
            (session_id,),
        )
        row = cur.fetchone()
        conn.close()

        if not row or not row[0]:
            return []

        import json
        data = json.loads(row[0])
        messages_raw = data.get("runs", [])

        # Ogni "run" ha user message + assistant message; appiattisco e prendo gli ultimi N
        flat: list[dict] = []
        for run in messages_raw:
            if msg := run.get("message"):
                flat.append({"role": "user", "content": msg.get("content", "")})
            if resp := run.get("response"):
                flat.append({"role": "assistant", "content": resp.get("content", "")})

        window = flat[-n:]
        return [Message(role=m["role"], content=m["content"]) for m in window if m["content"]]

    except Exception:
        return []  # se il db non esiste ancora o la struttura è diversa, partiamo vuoti


# ---------------------------------------------------------------------------
# Router LLM
# ---------------------------------------------------------------------------

async def _route(text: str, history: list[Message]) -> str:
    """
    Chiama gpt-4o-mini senza tool per decidere OBSERVER o OPERATOR.
    Ritorna 'OBSERVER' o 'OPERATOR' (fallback OBSERVER in caso di errore).
    """
    router = Agent(
        model=OpenRouter(id="openai/gpt-4o-mini"),
        instructions=_ROUTER_PROMPT,
        markdown=False,
    )
    # Passiamo la history come contesto anche al router per decisioni più accurate
    context = "\n".join(
        f"{m.role.upper()}: {m.content}" for m in history[-4:]  # ultimi 4 per il router
    )
    prompt = f"{context}\nUSER: {text}" if context else text

    run = await router.arun(prompt)
    decision = (run.content or "").strip().upper()
    return "OPERATOR" if "OPERATOR" in decision else "OBSERVER"


# ---------------------------------------------------------------------------
# Entry point pubblico
# ---------------------------------------------------------------------------

_REAL_TOOLS = {"run_shell", "deploy_repo", "stop_deployment", "restart_deployment"}


async def process_message(user_id: int, text: str) -> str:
    observer, operator = _get_agents(user_id)
    history = _get_history(str(user_id))

    decision = await _route(text, history)
    logger.info("Router → %s", decision)
    agent = operator if decision == "OPERATOR" else observer

    broadcast("router_decision", {"agent": decision, "message_preview": text[:50]})

    state.tools_called_this_run.clear()
    run = await agent.arun(text, additional_messages=history)
    state.last_run_operated = bool(state.tools_called_this_run & _REAL_TOOLS)

    content = run.content
    if isinstance(content, list):
        response = " ".join(block.text for block in content if hasattr(block, "text"))
    else:
        response = str(content) if content else "Nessuna risposta."

    broadcast("agent_response", {"agent": decision, "response_preview": response[:100]})
    return response
