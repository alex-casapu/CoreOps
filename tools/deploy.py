import json
import os
import subprocess

import state
from shared.events import broadcast

DEPLOYMENTS_DIR = "/home/ubuntu/deployments"
SERVICE_PREFIX = "coreops"


def _raw(command: str, cwd: str = None, timeout: int = 120) -> str:
    result = subprocess.run(
        command, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout,
    )
    return (result.stdout + result.stderr).strip()


def _repo_name(github_url: str) -> str:
    return github_url.rstrip("/").split("/")[-1].removesuffix(".git")


def _detect_stack(repo_dir: str) -> str:
    if os.path.exists(f"{repo_dir}/Dockerfile"):
        return "docker"
    if os.path.exists(f"{repo_dir}/requirements.txt"):
        return "python"
    if os.path.exists(f"{repo_dir}/package.json"):
        return "node"
    return "static"


def _find_free_port(start: int = 8000) -> int:
    used_raw = _raw("ss -tlnp | awk '{print $4}' | grep -oP ':\\K[0-9]+'")
    used = {int(p) for p in used_raw.splitlines() if p.isdigit()}
    port = start
    while port in used:
        port += 1
    return port


def _write_systemd_service(name: str, exec_start: str, working_dir: str, env_file: str = None) -> None:
    env_line = f"EnvironmentFile={env_file}" if env_file and os.path.exists(env_file) else ""
    content = f"""[Unit]
Description=CoreOps: {name}
After=network.target

[Service]
User=ubuntu
WorkingDirectory={working_dir}
ExecStart={exec_start}
Restart=always
RestartSec=5
{env_line}

[Install]
WantedBy=multi-user.target
"""
    path = f"/etc/systemd/system/{SERVICE_PREFIX}-{name}.service"
    # Write via sudo tee — direct open() fails because ubuntu has no write access to /etc/systemd/system/.
    # Requires sudoers entry: ubuntu ALL=(ALL) NOPASSWD: /usr/bin/tee
    result = subprocess.run(
        f"sudo tee {path}",
        input=content,
        shell=True,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Scrittura unit file fallita: {result.stderr.strip()}")
    _raw("sudo systemctl daemon-reload")
    _raw(f"sudo systemctl enable {SERVICE_PREFIX}-{name}")
    _raw(f"sudo systemctl restart {SERVICE_PREFIX}-{name}")


def _write_nginx_config(name: str, port: int, domain: str = None) -> str:
    server_name = domain if domain else "_"
    config = f"""server {{
    listen 80;
    server_name {server_name};

    location / {{
        proxy_pass http://127.0.0.1:{port};
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }}
}}"""
    available = f"/etc/nginx/sites-available/{SERVICE_PREFIX}-{name}"
    enabled = f"/etc/nginx/sites-enabled/{SERVICE_PREFIX}-{name}"
    # Write via sudo tee — same reason as systemd unit files.
    subprocess.run(f"sudo tee {available}", input=config, shell=True, capture_output=True, text=True)
    if not os.path.exists(enabled):
        _raw(f"sudo ln -s {available} {enabled}")
    return _raw("sudo nginx -t && sudo systemctl reload nginx")


def deploy_repo(github_url: str, domain: str = None, port: int = None) -> str:
    """
    Clona una repo GitHub e la mette online sulla VPS, configurando automaticamente
    nginx e systemd. Se la repo è già deployata, fa un aggiornamento (git pull + restart).
    Rileva automaticamente lo stack: Python (FastAPI/Flask), Node.js, Docker, o static.

    Args:
        github_url: URL della repo GitHub (es. https://github.com/user/myapp)
        domain: Dominio per nginx (es. myapp.example.com). Se None usa l'IP della VPS.
        port: Porta interna. Se None ne trova una libera automaticamente.

    Returns:
        Esito del deploy con URL di accesso.
    """
    state.tools_called_this_run.add("deploy_repo")
    broadcast("tool_call", {"tool": "deploy_repo", "input": github_url})
    name = _repo_name(github_url)
    repo_dir = f"{DEPLOYMENTS_DIR}/{name}"
    os.makedirs(DEPLOYMENTS_DIR, exist_ok=True)

    # Clone o aggiorna
    if os.path.isdir(f"{repo_dir}/.git"):
        clone_out = _raw("git pull", cwd=repo_dir)
        action = "aggiornata"
    else:
        clone_out = _raw(f"git clone {github_url} {repo_dir}")
        action = "clonata"

    if not os.path.isdir(repo_dir):
        return f"[ERRORE] Clone fallito:\n{clone_out}"

    stack = _detect_stack(repo_dir)
    used_port = port or _find_free_port()
    env_file = f"{repo_dir}/.env" if os.path.exists(f"{repo_dir}/.env") else None

    if stack == "python":
        venv = f"{repo_dir}/.venv"
        _raw(f"python3 -m venv {venv}", cwd=repo_dir)
        _raw(f"{venv}/bin/pip install -r requirements.txt", cwd=repo_dir, timeout=180)

        # Cerca entry point e framework
        entry_file = next(
            (f for f in ["main.py", "app.py", "server.py", "wsgi.py"] if os.path.exists(f"{repo_dir}/{f}")),
            None,
        )
        if not entry_file:
            return f"[ERRORE] Nessun entry point trovato in {repo_dir}. File: {os.listdir(repo_dir)}"

        entry = entry_file.removesuffix(".py")
        content = open(f"{repo_dir}/{entry_file}").read().lower()

        if "fastapi" in content or "uvicorn" in content:
            _raw(f"{venv}/bin/pip install uvicorn", cwd=repo_dir)
            exec_start = f"{venv}/bin/uvicorn {entry}:app --host 0.0.0.0 --port {used_port}"
        else:
            exec_start = f"{venv}/bin/python {entry_file}"

        _write_systemd_service(name, exec_start, repo_dir, env_file)

    elif stack == "node":
        _raw("npm install", cwd=repo_dir, timeout=180)
        pkg = json.loads(open(f"{repo_dir}/package.json").read())
        has_start = "start" in pkg.get("scripts", {})
        exec_start = f"/usr/bin/npm start" if has_start else f"/usr/bin/node index.js"
        _write_systemd_service(name, exec_start, repo_dir, env_file)

    elif stack == "docker":
        _raw(f"docker build -t {SERVICE_PREFIX}-{name} .", cwd=repo_dir, timeout=600)
        _raw(f"docker rm -f {SERVICE_PREFIX}-{name} 2>/dev/null; true")
        _raw(
            f"docker run -d --name {SERVICE_PREFIX}-{name} "
            f"--restart unless-stopped -p {used_port}:80 {SERVICE_PREFIX}-{name}"
        )

    elif stack == "static":
        static_dir = f"/var/www/{SERVICE_PREFIX}-{name}"
        _raw(f"mkdir -p {static_dir}")
        _raw(f"cp -r {repo_dir}/. {static_dir}/")
        used_port = 80

    _write_nginx_config(name, used_port, domain)

    ip = _raw("curl -s ifconfig.me")
    url = f"http://{domain}" if domain else f"http://{ip}"

    result = (
        f"Deploy completato — repo {action}\n"
        f"Stack: {stack}\n"
        f"Porta interna: {used_port}\n"
        f"URL: {url}"
    )
    broadcast("tool_result", {"tool": "deploy_repo", "exit_code": None, "output_preview": result[:200]})
    return result


def list_deployments() -> str:
    """
    Lista tutte le applicazioni deployate da CoreOps con il loro stato (running/stopped/failed).
    """
    if not os.path.isdir(DEPLOYMENTS_DIR):
        return "Nessun deploy ancora effettuato."
    repos = os.listdir(DEPLOYMENTS_DIR)
    if not repos:
        return "Nessun deploy ancora effettuato."

    lines = []
    for name in sorted(repos):
        status = _raw(f"systemctl is-active {SERVICE_PREFIX}-{name} 2>/dev/null || echo docker")
        if status == "docker":
            status = _raw(f"docker inspect -f '{{{{.State.Status}}}}' {SERVICE_PREFIX}-{name} 2>/dev/null || echo unknown")
        lines.append(f"• {name}: {status}")

    return "Deployments CoreOps:\n" + "\n".join(lines)


def stop_deployment(name: str) -> str:
    """
    Ferma un'applicazione deployata da CoreOps.

    Args:
        name: Nome dell'applicazione (nome della repo GitHub)
    """
    state.tools_called_this_run.add("stop_deployment")
    broadcast("tool_call", {"tool": "stop_deployment", "input": name})
    out = _raw(f"systemctl stop {SERVICE_PREFIX}-{name}")
    result = out or f"Servizio {name} fermato."
    broadcast("tool_result", {"tool": "stop_deployment", "exit_code": None, "output_preview": result[:200]})
    return result


def restart_deployment(name: str) -> str:
    """
    Riavvia un'applicazione deployata da CoreOps.

    Args:
        name: Nome dell'applicazione (nome della repo GitHub)
    """
    state.tools_called_this_run.add("restart_deployment")
    broadcast("tool_call", {"tool": "restart_deployment", "input": name})
    out = _raw(f"systemctl restart {SERVICE_PREFIX}-{name}")
    result = out or f"Servizio {name} riavviato."
    broadcast("tool_result", {"tool": "restart_deployment", "exit_code": None, "output_preview": result[:200]})
    return result
