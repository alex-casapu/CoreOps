import re
import subprocess
from datetime import datetime, timezone

import state
from shared.events import broadcast
from state import current_user_id, pending_confirmations

# Pattern che indicano un processo in background (sopravvive al timeout del tool)
_BG_PATTERN = re.compile(r"(^|\s)(nohup|disown)\b|&\s*$|\|\s*screen\b|\|\s*tmux\b")

# ---------------------------------------------------------------------------
# Normalizzazione
# ---------------------------------------------------------------------------

def _normalize(command: str) -> str:
    """Lowercase, collassa spazi, rimuove sudo iniziale con eventuali flag."""
    cmd = command.lower().strip()
    cmd = re.sub(r"\s+", " ", cmd)
    cmd = re.sub(r"^(sudo(\s+-\S+)*\s+)", "", cmd).strip()
    return cmd


# ---------------------------------------------------------------------------
# Blacklist permanente
# ---------------------------------------------------------------------------

def _check_blocked(normalized: str, original: str) -> str | None:
    """Restituisce un messaggio di errore se il comando è bloccato, None altrimenti."""

    # iptables: qualsiasi modifica (-F/--flush, -D, -I, -R)
    if re.search(r"\biptables\b", normalized) and re.search(
        r"(\s|^)(-[a-z]*[fdir]+|--flush)\b", normalized
    ):
        return (
            "[BLOCCATO] Modifica diretta di iptables non consentita: rischio perdita accesso SSH.\n"
            "Alternativa sicura: usa 'ufw' (es. 'ufw allow 80/tcp', 'ufw status verbose')."
        )

    # rm -rf su path di sistema
    if _is_dangerous_rm(normalized):
        return (
            "[BLOCCATO] rm -rf su path di sistema non consentito: operazione irreversibile.\n"
            "Specifica un percorso al di fuori di /etc /usr /bin /boot /lib /sbin /dev /proc /sys."
        )

    # systemctl stop/disable ssh|sshd
    if (
        re.search(r"\bsystemctl\b", normalized)
        and re.search(r"\b(stop|disable)\b", normalized)
        and re.search(r"\b(ssh|sshd)\b", normalized)
    ):
        return (
            "[BLOCCATO] Stop/disable del servizio SSH non consentito: renderebbe la VPS irraggiungibile.\n"
            "Per riconfigurare SSH modifica /etc/ssh/sshd_config, poi usa 'systemctl restart ssh'."
        )

    # dd su block device di sistema
    if re.search(r"\bdd\b", normalized) and re.search(
        r"\bof=/dev/(sda\w*|sdb\w*|sdc\w*|nvme\w+|vda\w*|vdb\w*|xvda\w*)\b", normalized
    ):
        return (
            "[BLOCCATO] dd su device di sistema non consentito: causerebbe perdita irreversibile di dati.\n"
            "Specifica un file come destinazione, non un block device."
        )

    return None


def _is_dangerous_rm(cmd: str) -> bool:
    if not re.search(r"\brm\b", cmd):
        return False
    # -rf, -fr, -r -f, --recursive --force, ecc.
    has_recursive = bool(re.search(r"(^|\s)-[a-z]*r\b|-r(\s|$)|--recursive", cmd))
    has_force = bool(re.search(r"(^|\s)-[a-z]*f\b|-f(\s|$)|--force", cmd))
    has_system_path = bool(re.search(
        r"\s(/\s*$|/(etc|usr|bin|boot|lib|lib64|sbin|dev|proc|sys)(\s|/|$))", cmd
    ))
    return has_recursive and has_force and has_system_path


# ---------------------------------------------------------------------------
# Comandi che richiedono conferma esplicita
# ---------------------------------------------------------------------------

_CONFIRMATION_RE = re.compile(r"\b(shutdown|reboot|halt|poweroff)\b")


def _check_confirmation_required(normalized: str) -> bool:
    return bool(_CONFIRMATION_RE.search(normalized))


# ---------------------------------------------------------------------------
# Tool principale
# ---------------------------------------------------------------------------

def run_shell(command: str, working_dir: str = "/home/ubuntu", timeout: int = 60) -> str:
    """
    Esegue un comando bash sulla VPS e restituisce l'output completo.
    Prima dell'esecuzione applica una blacklist di sicurezza.
    Alcuni comandi (shutdown, reboot, halt, poweroff) richiedono conferma esplicita dell'utente.

    Args:
        command: Comando bash da eseguire (supporta pipe, &&, ecc.)
        working_dir: Directory di lavoro (default /home/ubuntu)
        timeout: Timeout in secondi (default 60)

    Returns:
        Output del comando con exit code, oppure messaggio di errore/conferma.
    """
    normalized = _normalize(command)

    # 1. Blacklist permanente
    blocked = _check_blocked(normalized, command)
    if blocked:
        return blocked

    # 2. Comandi che richiedono CONFERMO
    if _check_confirmation_required(normalized):
        user_id = current_user_id.get()
        if user_id is not None:
            pending_confirmations[user_id] = command
        return (
            f"[CONFERMA RICHIESTA] Il comando '{command}' può rendere la VPS temporaneamente "
            "irraggiungibile.\n"
            "Informa l'utente che deve rispondere con la parola esatta CONFERMO per procedere, "
            "o qualsiasi altro messaggio per annullare."
        )

    # 3. Esecuzione normale
    state.tools_called_this_run.add("run_shell")
    broadcast("tool_call", {"tool": "run_shell", "input": command})

    # Track background processes so the agent can report them accurately
    if _BG_PATTERN.search(normalized):
        state.background_processes.append({
            "command": command,
            "started_at": datetime.now(timezone.utc).isoformat(),
        })
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=working_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = (result.stdout + result.stderr).strip()
        broadcast("tool_result", {
            "tool": "run_shell",
            "exit_code": result.returncode,
            "output_preview": output[:200],
        })
        prefix = f"[exit {result.returncode}]"
        return f"{prefix}\n{output}" if output else f"{prefix} (nessun output)"
    except subprocess.TimeoutExpired:
        broadcast("tool_result", {"tool": "run_shell", "exit_code": -1, "output_preview": f"TIMEOUT dopo {timeout}s"})
        return f"[TIMEOUT] Comando interrotto dopo {timeout}s"
    except Exception as e:
        broadcast("tool_result", {"tool": "run_shell", "exit_code": -1, "output_preview": str(e)})
        return f"[ERRORE] {e}"


def list_background_processes() -> str:
    """
    Lista i processi in background avviati dall'agente in questa sessione di processo.
    Utile per tenere traccia di nohup/& che continuano a girare dopo il timeout del tool.
    """
    if not state.background_processes:
        return "Nessun processo in background avviato in questa sessione."
    lines = [f"• {p['started_at'][:19]}  {p['command']}" for p in state.background_processes]
    return "Processi in background tracciati:\n" + "\n".join(lines)
