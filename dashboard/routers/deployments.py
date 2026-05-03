import os
import subprocess

from fastapi import APIRouter, HTTPException

router = APIRouter()

_DEPLOYMENTS_DIR = "/home/ubuntu/deployments"
_PREFIX = "coreops"


def _raw(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
    return (r.stdout + r.stderr).strip()


@router.get("")
async def list_deployments():
    if not os.path.isdir(_DEPLOYMENTS_DIR):
        return {"deployments": []}

    names = sorted(os.listdir(_DEPLOYMENTS_DIR))
    result = []
    for name in names:
        status = _raw(f"systemctl is-active {_PREFIX}-{name}")
        result.append({"name": name, "status": status})

    return {"deployments": result}


@router.post("/{name}/start")
async def start_deployment(name: str):
    out = _raw(f"systemctl start {_PREFIX}-{name}")
    status = _raw(f"systemctl is-active {_PREFIX}-{name}")
    return {"name": name, "status": status, "output": out}


@router.post("/{name}/stop")
async def stop_deployment(name: str):
    out = _raw(f"systemctl stop {_PREFIX}-{name}")
    status = _raw(f"systemctl is-active {_PREFIX}-{name}")
    return {"name": name, "status": status, "output": out}


@router.post("/{name}/restart")
async def restart_deployment(name: str):
    out = _raw(f"systemctl restart {_PREFIX}-{name}")
    status = _raw(f"systemctl is-active {_PREFIX}-{name}")
    return {"name": name, "status": status, "output": out}


@router.get("/{name}/logs")
async def deployment_logs(name: str, lines: int = 100):
    out = _raw(f"journalctl -u {_PREFIX}-{name} -n {lines} --no-pager")
    return {"name": name, "logs": out}
