import subprocess


def run_shell(command: str, working_dir: str = "/home/ubuntu", timeout: int = 60) -> str:
    """
    Esegue un comando bash sulla VPS e restituisce l'output completo.
    Usa questo tool per qualsiasi operazione di sistema: leggere file, gestire processi,
    controllare configurazioni, installare pacchetti, ecc.

    Args:
        command: Comando bash da eseguire (supporta pipe, &&, ecc.)
        working_dir: Directory di lavoro (default /home/ubuntu)
        timeout: Timeout in secondi (default 60, usa valori più alti per operazioni lunghe)

    Returns:
        Output del comando con exit code. Exit 0 = successo, altro = errore.
    """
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
        prefix = f"[exit {result.returncode}]"
        return f"{prefix}\n{output}" if output else f"{prefix} (nessun output)"
    except subprocess.TimeoutExpired:
        return f"[TIMEOUT] Comando interrotto dopo {timeout}s"
    except Exception as e:
        return f"[ERRORE] {e}"
