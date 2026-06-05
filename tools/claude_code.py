import subprocess

import state
from shared.events import broadcast


def run_claude_code(task: str, working_dir: str = "/home/ubuntu") -> str:
    """
    Delega un task di coding complesso a Claude Code CLI.
    Usalo per: fix di bug, analisi codice, refactoring, scrittura test, lettura e modifica
    di file con ragionamento. Claude Code ha accesso diretto ai file nella directory specificata.
    Preferiscilo a run_shell per qualsiasi task che richiede comprensione del codice.

    Args:
        task: Descrizione dettagliata del task (più dettagli = risultati migliori).
        working_dir: Directory del progetto su cui operare.

    Returns:
        Output di Claude Code con le azioni eseguite.
    """
    state.tools_called_this_run.add("run_claude_code")
    broadcast("tool_call", {"tool": "run_claude_code", "input": task[:200]})

    try:
        result = subprocess.run(
            ["claude", "--print", task],
            cwd=working_dir,
            capture_output=True,
            text=True,
            timeout=300,
        )
        output = (result.stdout + result.stderr).strip() or "[Nessun output da Claude Code]"
        broadcast("tool_result", {
            "tool": "run_claude_code",
            "exit_code": result.returncode,
            "output_preview": output[:200],
        })
        return output

    except FileNotFoundError:
        return (
            "[ERRORE] Claude Code CLI non trovato sulla VPS.\n"
            "Installalo con: npm install -g @anthropic-ai/claude-code\n"
            "Poi autenticati con: claude"
        )
    except subprocess.TimeoutExpired:
        return "[TIMEOUT] Claude Code ha superato i 5 minuti. Prova un task più specifico."
    except Exception as exc:
        return f"[ERRORE] {exc}"
