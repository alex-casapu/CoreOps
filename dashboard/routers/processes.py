import subprocess

from fastapi import APIRouter

router = APIRouter()


def _raw(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
    return (r.stdout + r.stderr).strip()


@router.get("")
async def get_processes():
    raw = _raw("ps aux --sort=-%cpu | head -21")
    lines = raw.splitlines()
    if not lines:
        return {"processes": []}

    headers = lines[0].split(None, 10)
    processes = []
    for line in lines[1:]:
        parts = line.split(None, 10)
        if len(parts) < 11:
            continue
        processes.append({
            "user": parts[0],
            "pid": parts[1],
            "cpu": parts[2],
            "mem": parts[3],
            "command": parts[10],
        })

    return {"processes": processes}
