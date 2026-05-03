import os
import signal
import subprocess

from fastapi import APIRouter, HTTPException

router = APIRouter()


def _raw(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
    return (r.stdout + r.stderr).strip()


@router.get("")
async def get_processes():
    raw = _raw("ps aux --sort=-%cpu")
    lines = raw.splitlines()
    if len(lines) < 2:
        return {"processes": []}

    processes = []
    for line in lines[1:21]:  # top 20
        parts = line.split(None, 10)
        if len(parts) < 11:
            continue

        try:
            ram_mb = round(int(parts[5]) / 1024, 1)
        except (ValueError, IndexError):
            ram_mb = 0.0

        command = parts[10]
        first_token = command.split()[0] if command else command
        name = os.path.basename(first_token).lstrip("-")

        processes.append({
            "user": parts[0],
            "pid": parts[1],
            "cpu": parts[2],
            "ram_mb": ram_mb,
            "name": name,
            "command": command,
        })

    return {"processes": processes}


@router.delete("/{pid}")
async def kill_process(pid: int):
    # Verify the process exists before attempting kill.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        raise HTTPException(status_code=404, detail=f"Processo {pid} non trovato")
    except PermissionError:
        pass  # Process exists but owned by another user — attempt kill anyway.

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        raise HTTPException(status_code=404, detail=f"Processo {pid} non trovato (già terminato)")
    except PermissionError:
        raise HTTPException(status_code=403, detail=f"Permessi insufficienti per terminare il processo {pid}")

    return {"pid": pid, "status": "terminated"}
