import subprocess


def _raw(command: str) -> str:
    result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=10)
    return (result.stdout + result.stderr).strip()


def get_system_status() -> str:
    """
    Restituisce lo stato attuale della VPS: CPU, RAM, disco, uptime e load average.
    Usa questo tool quando l'utente chiede come sta la VPS, se ci sono problemi di risorse,
    o come check iniziale prima di un deploy.
    """
    uptime = _raw("uptime -p")
    load = _raw("cat /proc/loadavg | awk '{print $1, $2, $3}'")
    cpu = _raw("top -bn1 | grep 'Cpu(s)' | awk '{print $2}'")
    ram = _raw("free -h | grep Mem | awk '{print \"usata:\", $3, \"/ totale:\", $2}'")
    disk = _raw("df -h / | tail -1 | awk '{print $3 \"/\" $2, \"(\" $5 \")\"}'")

    return (
        f"Stato VPS\n"
        f"Uptime: {uptime}\n"
        f"Load: {load}\n"
        f"CPU: {cpu}%\n"
        f"RAM: {ram}\n"
        f"Disco /: {disk}"
    )


def list_services() -> str:
    """
    Lista i servizi systemd in esecuzione e quelli in stato failed.
    Usa questo tool per capire cosa sta girando sulla VPS e se ci sono servizi in crash.
    """
    active = _raw(
        "systemctl list-units --type=service --state=running --no-pager --no-legend "
        "| awk '{print $1}' | head -20"
    )
    failed = _raw(
        "systemctl list-units --type=service --state=failed --no-pager --no-legend"
    )
    failed_block = f"\nServizi falliti:\n{failed}" if failed else "\nNessun servizio fallito."
    return f"Servizi attivi:\n{active}{failed_block}"


def get_logs(service_name: str, lines: int = 50) -> str:
    """
    Restituisce gli ultimi N log di un servizio systemd.
    Usa questo tool per diagnosticare crash, errori o comportamenti anomali di un servizio.

    Args:
        service_name: Nome del servizio (es. nginx, coreops-myapp)
        lines: Numero di righe di log da leggere (default 50)
    """
    result = subprocess.run(
        f"journalctl -u {service_name} -n {lines} --no-pager",
        shell=True, capture_output=True, text=True, timeout=10,
    )
    return (result.stdout + result.stderr).strip() or "Nessun log trovato."


def get_open_ports() -> str:
    """
    Lista le porte TCP in ascolto sulla VPS con i processi associati.
    Usa questo tool per vedere quali applicazioni sono esposte e su quale porta.
    """
    return _raw("ss -tlnp")
