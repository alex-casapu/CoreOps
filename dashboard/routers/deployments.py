import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

router = APIRouter()

_DEPLOYMENTS_DIR = "/home/ubuntu/deployments"
_PREFIX = "coreops"
_NGINX_AVAIL = "/etc/nginx/sites-available"
_NGINX_ENABLED = "/etc/nginx/sites-enabled"
_SYSTEMD_DIR = "/etc/systemd/system"


def _raw(cmd: str, timeout: int = 15) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return (r.stdout + r.stderr).strip()


def _parse_nginx(name: str) -> tuple[Optional[int], Optional[str]]:
    """Extract (port, url) from the nginx config written by deploy_repo."""
    conf = Path(f"{_NGINX_AVAIL}/{_PREFIX}-{name}")
    if not conf.exists():
        return None, None
    text = conf.read_text()
    pm = re.search(r"proxy_pass http://127\.0\.0\.1:(\d+)", text)
    port = int(pm.group(1)) if pm else None
    sm = re.search(r"server_name\s+([^;]+);", text)
    sn = sm.group(1).strip() if sm else None
    url = f"http://{sn}" if sn and sn != "_" else None
    return port, url


def _repo_name(github_url: str) -> str:
    return github_url.rstrip("/").split("/")[-1].removesuffix(".git")


# ── GET /api/deployments ──────────────────────────────────────────────────────

@router.get("")
async def list_deployments():
    if not os.path.isdir(_DEPLOYMENTS_DIR):
        return {"deployments": []}

    names = sorted(
        n for n in os.listdir(_DEPLOYMENTS_DIR)
        if os.path.isdir(f"{_DEPLOYMENTS_DIR}/{n}")
    )
    result = []
    for name in names:
        status = _raw(f"systemctl is-active {_PREFIX}-{name}")
        port, url = _parse_nginx(name)
        result.append({"name": name, "status": status, "port": port, "url": url})

    return {"deployments": result}


# ── POST /api/deployments/{name}/stop|restart ─────────────────────────────────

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


# ── GET /api/deployments/{name}/logs ─────────────────────────────────────────

@router.get("/{name}/logs")
async def deployment_logs(name: str, lines: int = 100):
    out = _raw(f"journalctl -u {_PREFIX}-{name} -n {lines} --no-pager")
    return {"name": name, "logs": out}


# ── DELETE /api/deployments/{name} ───────────────────────────────────────────

@router.delete("/{name}")
async def delete_deployment(name: str):
    repo_dir = f"{_DEPLOYMENTS_DIR}/{name}"
    if not os.path.isdir(repo_dir):
        raise HTTPException(status_code=404, detail=f"Deployment '{name}' non trovato")

    # Stop and remove systemd service
    _raw(f"systemctl stop {_PREFIX}-{name}")
    _raw(f"systemctl disable {_PREFIX}-{name}")
    svc = Path(f"{_SYSTEMD_DIR}/{_PREFIX}-{name}.service")
    if svc.exists():
        svc.unlink()
    _raw("systemctl daemon-reload")

    # Remove nginx config and symlink
    nginx_enabled = Path(f"{_NGINX_ENABLED}/{_PREFIX}-{name}")
    nginx_avail = Path(f"{_NGINX_AVAIL}/{_PREFIX}-{name}")
    if nginx_enabled.is_symlink():
        nginx_enabled.unlink()
    if nginx_avail.exists():
        nginx_avail.unlink()
    _raw("nginx -t && systemctl reload nginx")

    # Remove project directory
    shutil.rmtree(repo_dir, ignore_errors=True)

    return {"name": name, "status": "deleted"}


# ── POST /api/deployments (deploy new app) ────────────────────────────────────

class DeployRequest(BaseModel):
    github_url: str
    domain: Optional[str] = None
    port: Optional[int] = None


def _run_deploy(github_url: str, domain: Optional[str], port: Optional[int]) -> None:
    # Lazy import so the module loads even when tools/ isn't in sys.path yet
    # (e.g. during tests). In production run.py adds ROOT to sys.path first.
    try:
        from tools.deploy import deploy_repo  # noqa: PLC0415
        deploy_repo(github_url, domain, port)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).error("Background deploy failed: %s", exc)


@router.post("")
async def create_deployment(payload: DeployRequest, background_tasks: BackgroundTasks):
    name = _repo_name(payload.github_url)
    background_tasks.add_task(_run_deploy, payload.github_url, payload.domain, payload.port)
    return {"status": "started", "name": name}
