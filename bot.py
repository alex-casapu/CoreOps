"""
CoreOps — Telegram bot + VPS agent
Avvio: python bot.py
"""

import asyncio
import logging
import os
import subprocess

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

from agent import process_message
from state import current_user_id, pending_confirmations

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

OWNER_ID = 972282629
MONITOR_INTERVAL = 600  # secondi tra ogni check (10 minuti)
DISK_THRESHOLD = 85     # % disco oltre cui avvisare
RAM_THRESHOLD = 90      # % RAM oltre cui avvisare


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
    """Spezza messaggi lunghi rispettando il limite Telegram di 4096 caratteri."""
    limit = 4000
    for i in range(0, len(text), limit):
        await update.message.reply_text(text[i : i + limit])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "CoreOps attivo.\n"
        "Posso controllare la tua VPS, fare deploy da GitHub, leggere log e molto altro.\n"
        "Cosa vuoi fare?"
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    text = update.message.text.strip()

    # --- Gestione conferma comandi pericolosi ---
    if user_id in pending_confirmations:
        pending_cmd = pending_confirmations[user_id]
        if text.upper() == "CONFERMO":
            logger.info("Conferma ricevuta da %s per: %s", user_id, pending_cmd)
            del pending_confirmations[user_id]
            await update.message.chat.send_action("typing")
            result = _execute_confirmed(pending_cmd)
            await update.message.reply_text(f"Eseguito: `{pending_cmd}`\n\n{result}")
        else:
            logger.info("Conferma annullata da %s", user_id)
            del pending_confirmations[user_id]
            await update.message.reply_text(
                "Operazione annullata. Procedo con la tua nuova richiesta...\n"
            )
            # Fall through: processa il nuovo messaggio normalmente
            await _process_and_reply(update, user_id, text)
        return

    # --- Flusso normale ---
    await _process_and_reply(update, user_id, text)


async def _process_and_reply(update: Update, user_id: int, text: str) -> None:
    logger.info("Messaggio da %s: %s", user_id, text)
    await update.message.chat.send_action("typing")

    # Inietta lo user_id nel context var prima di chiamare l'agente
    token = current_user_id.set(user_id)
    try:
        response = await process_message(user_id, text)
    finally:
        current_user_id.reset(token)

    await _send_long(update, response)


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
                msg = "Attenzione VPS:\n" + "\n\n".join(f"• {a}" for a in alerts)
                await app.bot.send_message(chat_id=OWNER_ID, text=msg)

        except Exception as e:
            logger.error("Errore monitor VPS: %s", e)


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
