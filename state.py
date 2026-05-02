"""
Stato condiviso tra bot.py e tools/shell.py.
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
