import subprocess


def run_claude_code(task: str, working_dir: str = "/home/ubuntu") -> str:
    """
    Invoca Claude Code CLI per eseguire task di coding complessi su un progetto:
    fix di bug, aggiunta di feature, refactoring, analisi codice, scrittura test.
    Claude Code ha accesso diretto ai file nella directory specificata.
    Preferisci questo tool a run_shell per task che richiedono ragionamento sul codice.

    Args:
        task: Descrizione dettagliata del task da eseguire (più dettagli dai, meglio lavora)
        working_dir: Directory del progetto su cui operare

    Returns:
        Output di Claude Code con le azioni eseguite.
    """
    try:
        result = subprocess.run(
            ["claude", "--print", task],
            cwd=working_dir,
            capture_output=True,
            text=True,
            timeout=300,
        )
        output = (result.stdout + result.stderr).strip()
        return output or "[Nessun output da Claude Code]"
    except FileNotFoundError:
        return (
            "[ERRORE] Claude Code CLI non trovato sulla VPS.\n"
            "Installalo con: npm install -g @anthropic-ai/claude-code\n"
            "Poi autenticati con: claude"
        )
    except subprocess.TimeoutExpired:
        return "[TIMEOUT] Claude Code ha superato i 5 minuti. Prova un task più specifico."
    except Exception as e:
        return f"[ERRORE] {e}"
