"""
Servizio Telegram bot. Ascolta i messaggi e li passa all'agente AI.
Avvio: python bot.py
"""

import asyncio
import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

from agent import process_message

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Bot attivo. Scrivi un messaggio per parlare con l'agente.")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    text = update.message.text

    logger.info("Messaggio da %s: %s", user_id, text)

    await update.message.chat.send_action("typing")
    response = await process_message(user_id, text)
    await update.message.reply_text(response)


async def main() -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    app = Application.builder().token(token).build()

    allowed = filters.User(user_id=972282629)
    app.add_handler(CommandHandler("start", start, filters=allowed))
    app.add_handler(MessageHandler(allowed & filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot in ascolto...")
    async with app:
        await app.start()
        await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
        await asyncio.Event().wait()  # attende finché non si preme Ctrl+C


if __name__ == "__main__":
    asyncio.run(main())
