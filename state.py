"""
Stato condiviso tra bot.py, agent.py e tools/.
Usa ContextVar per passare lo user_id corrente senza accoppiamento diretto.
"""
import contextvars
from typing import Optional

# Iniettato da bot.py prima di ogni process_message(); letto da run_shell()
current_user_id: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar(
    "current_user_id", default=None
)

# user_id → comando in attesa di CONFERMO
pending_confirmations: dict[int, str] = {}

# Tool "reali" invocati durante l'ultima run (pulito da agent.py prima di ogni run)
tools_called_this_run: set[str] = set()

# True se l'ultima run era dell'OperatorAgent e ha invocato almeno un tool reale
last_run_operated: bool = False

# Servizi systemd in stato failed catturati PRIMA dell'operazione (da bot.py)
failed_services_before: set[str] = set()

# Processi in background avviati dall'agente in questa sessione di processo.
# Ogni entry: {"command": str, "started_at": str (ISO)}
background_processes: list[dict] = []
