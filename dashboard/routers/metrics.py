import subprocess

from fastapi import APIRouter

router = APIRouter()


def _raw(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
    return (r.stdout + r.stderr).strip()


@router.get("")
async def get_metrics():
    uptime = _raw("uptime -p")
    load = _raw("cat /proc/loadavg")
    load_1, load_5, load_15 = load.split()[:3]

    mem_lines = _raw("free -m").splitlines()
    mem = dict(zip(["total", "used", "free", "shared", "cache", "available"],
                   mem_lines[1].split()[1:]))

    disk_raw = _raw("df -m / | tail -1").split()
    disk = {"total_mb": int(disk_raw[1]), "used_mb": int(disk_raw[2]), "percent": disk_raw[4]}

    cpu_raw = _raw("top -bn1 | grep 'Cpu(s)'")
    cpu_idle = next((p for p in cpu_raw.split(",") if "id" in p), "0").strip().split()[0]
    cpu_percent = round(100 - float(cpu_idle.replace(",", ".")), 1)

    return {
        "uptime": uptime,
        "load": {"1m": load_1, "5m": load_5, "15m": load_15},
        "memory": mem,
        "disk": disk,
        "cpu_percent": cpu_percent,
    }
