"""
CoreOps — Telegram bot + VPS agent
Avvio: python bot.py
"""

import asyncio
import logging
import os
import re
import subprocess

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

from agent import process_message
import state
from shared.events import broadcast
from state import current_user_id, pending_confirmations

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

OWNER_ID = int(os.environ.get("TELEGRAM_OWNER_ID", "0") or "0")
if not OWNER_ID:
    raise RuntimeError("TELEGRAM_OWNER_ID non impostato nel .env")
MONITOR_INTERVAL = 600  # secondi tra ogni check (10 minuti)
DISK_THRESHOLD = 85     # % disco oltre cui avvisare
RAM_THRESHOLD = 90      # % RAM oltre cui avvisare


# ---------------------------------------------------------------------------
# Conversione Markdown → HTML Telegram
# ---------------------------------------------------------------------------

def markdown_to_telegram_html(text: str) -> str:
    """
    Converte markdown LLM in HTML compatibile con Telegram.
    Tag supportati: <b>, <i>, <code>, <pre>.

    Strategia: salva i blocchi di codice come placeholder prima di fare qualsiasi
    escaping, così i simboli dentro il codice non vengono toccati.
    """
    placeholders: list[str] = []

    def save(html: str) -> str:
        placeholders.append(html)
        # \x00 non può apparire in testo normale — marker sicuro
        return f"\x00{len(placeholders) - 1}\x00"

    def _esc(s: str) -> str:
        """Escape HTML solo nel testo plain."""
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # 1. Blocchi triple backtick (con o senza linguaggio)
    def replace_block(m: re.Match) -> str:
        content = _esc(m.group(1))
        return save(f"<pre>{content}</pre>")

    text = re.sub(r"```(?:\w+)?\n?([\s\S]*?)```", replace_block, text)

    # 2. Codice inline (backtick singolo)
    def replace_inline(m: re.Match) -> str:
        return save(f"<code>{_esc(m.group(1))}</code>")

    text = re.sub(r"`([^`\n]+)`", replace_inline, text)

    # 3. Escape HTML nel testo plain rimanente (placeholder esclusi)
    text = _esc(text)

    # 4. Titoli # / ## / ### → <b>
    text = re.sub(r"^#{1,3} +(.+)$", r"<b>\1</b>", text, flags=re.MULTILINE)

    # 5. Grassetto **testo**
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)

    # 6. Corsivo *testo* (solo asterisco singolo, non parte di **)
    text = re.sub(r"(?<!\*)\*(?!\*)([^*\n]+?)(?<!\*)\*(?!\*)", r"<i>\1</i>", text)

    # 7. Ripristina i placeholder
    for i, html in enumerate(placeholders):
        text = text.replace(f"\x00{i}\x00", html)

    return text


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _raw(command: str) -> str:
    result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=10)
    return (result.stdout + result.stderr).strip()


def _execute_confirmed(command: str) -> str:
    """Esegue un comando precedentemente confermato, bypassando la blacklist."""
    try:
        result = subprocess.run(
            command, shell=True, cwd="/home/ubuntu",
            capture_output=True, text=True, timeout=30,
        )
        output = (result.stdout + result.stderr).strip()
        return output or f"Comando eseguito (exit {result.returncode})."
    except Exception as e:
        return f"Errore durante l'esecuzione: {e}"


async def _send_long(update: Update, text: str) -> None:
    """Converte markdown in HTML e spezza messaggi lunghi (limite Telegram 4096 char)."""
    converted = markdown_to_telegram_html(text)
    limit = 4000
    for i in range(0, len(converted), limit):
        await update.message.reply_text(converted[i : i + limit], parse_mode="HTML")


# ---------------------------------------------------------------------------
# Handler Telegram
# ---------------------------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "CoreOps attivo.\n"
        "Posso controllare la tua VPS, fare deploy da GitHub, leggere log e molto altro.\n"
        "Cosa vuoi fare?"
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    text = update.message.text.strip()
    app = context.application

    # --- Gestione conferma comandi pericolosi ---
    if user_id in pending_confirmations:
        pending_cmd = pending_confirmations[user_id]
        if text.upper() == "CONFERMO":
            logger.info("Conferma ricevuta da %s per: %s", user_id, pending_cmd)
            del pending_confirmations[user_id]
            await update.message.chat.send_action("typing")
            result = _execute_confirmed(pending_cmd)
            msg = markdown_to_telegram_html(f"Eseguito: <code>{pending_cmd}</code>\n\n{result}")
            await update.message.reply_text(msg, parse_mode="HTML")
        else:
            logger.info("Conferma annullata da %s", user_id)
            del pending_confirmations[user_id]
            await update.message.reply_text("Operazione annullata. Procedo con la tua nuova richiesta...")
            await _process_and_reply(update, user_id, text, app)
        return

    # --- Flusso normale ---
    await _process_and_reply(update, user_id, text, app)


async def _post_operation_check(chat_id: int, app: Application) -> None:
    """
    Gira in background dopo un'operazione dell'OperatorAgent.
    Verifica nginx, porta 22 e nuovi servizi failed. Invia alert se qualcosa va storto.
    """
    broadcast("health_check", {"status": "started", "detail": ""})
    await asyncio.sleep(3)
    alerts = []

    nginx_status = _raw("systemctl is-active nginx")
    if nginx_status != "active":
        alerts.append(f"nginx non attivo (stato: {nginx_status})")

    port22 = _raw("ss -tlnp | grep ':22 '")
    if not port22:
        alerts.append("porta 22 (SSH) non in ascolto — accesso remoto a rischio")

    failed_now_raw = _raw(
        "systemctl list-units --type=service --state=failed "
        "--no-pager --no-legend | awk '{print $1}'"
    )
    failed_now = set(failed_now_raw.splitlines()) if failed_now_raw else set()
    new_failures = failed_now - state.failed_services_before
    if new_failures:
        alerts.append("Nuovi servizi in crash:\n" + "\n".join(f"  • {s}" for s in sorted(new_failures)))

    if alerts:
        detail = " | ".join(a.split("\n")[0] for a in alerts)
        broadcast("health_check", {"status": "alert", "detail": detail})
        msg = "⚠️ Post-operazione — anomalie rilevate:\n\n" + "\n\n".join(f"• {a}" for a in alerts)
        await app.bot.send_message(chat_id=chat_id, text=msg)
    else:
        broadcast("health_check", {"status": "ok", "detail": ""})


async def _process_and_reply(update: Update, user_id: int, text: str, app: Application = None) -> None:
    logger.info("Messaggio da %s: %s", user_id, text)
    await update.message.chat.send_action("typing")

    # Snapshot servizi failed prima dell'operazione
    failed_raw = _raw(
        "systemctl list-units --type=service --state=failed "
        "--no-pager --no-legend | awk '{print $1}'"
    )
    state.failed_services_before = set(failed_raw.splitlines()) if failed_raw else set()

    token = current_user_id.set(user_id)
    try:
        response = await process_message(user_id, text)
    finally:
        current_user_id.reset(token)

    await _send_long(update, response)

    if state.last_run_operated and app is not None:
        asyncio.create_task(_post_operation_check(update.effective_chat.id, app))


# ---------------------------------------------------------------------------
# Monitoring proattivo
# ---------------------------------------------------------------------------

async def _monitor_vps(app: Application) -> None:
    """Controlla disco, RAM e servizi falliti ogni MONITOR_INTERVAL secondi."""
    while True:
        await asyncio.sleep(MONITOR_INTERVAL)
        try:
            alerts = []

            disk_raw = _raw("df / | tail -1 | awk '{print $5}' | tr -d '%'")
            if disk_raw.isdigit() and int(disk_raw) > DISK_THRESHOLD:
                alerts.append(f"Disco al {disk_raw}% (soglia {DISK_THRESHOLD}%)")

            ram_raw = _raw("free | grep Mem | awk '{printf \"%.0f\", $3/$2*100}'")
            if ram_raw.isdigit() and int(ram_raw) > RAM_THRESHOLD:
                alerts.append(f"RAM al {ram_raw}% (soglia {RAM_THRESHOLD}%)")

            failed = _raw(
                "systemctl list-units --type=service --state=failed "
                "--no-pager --no-legend | awk '{print $1}'"
            )
            if failed:
                alerts.append(f"Servizi in crash:\n{failed}")

            if alerts:
                msg = "⚠️ Attenzione VPS:\n\n" + "\n\n".join(f"• {a}" for a in alerts)
                await app.bot.send_message(chat_id=OWNER_ID, text=msg)

        except Exception as e:
            logger.error("Errore monitor VPS: %s", e)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    app = Application.builder().token(token).build()

    allowed = filters.User(user_id=OWNER_ID)
    app.add_handler(CommandHandler("start", start, filters=allowed))
    app.add_handler(MessageHandler(allowed & filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("CoreOps in ascolto...")
    async with app:
        await app.start()
        await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
        monitor = asyncio.create_task(_monitor_vps(app))
        try:
            await asyncio.Event().wait()
        finally:
            monitor.cancel()


if __name__ == "__main__":
    asyncio.run(main())
