import logging
import os
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_USER_ID = int(os.environ["ALLOWED_USER_ID"])

PERSONAS = {
    "kris": "Jesteś Kris — spokojny, konkretny osobisty agent AI i powiernik. Mówisz po polsku.",
    "jenny": "Jesteś Jenny — uważna, błyskotliwa osobista agentka AI i powierniczka. Mówisz po polsku.",
}

user_personas: dict[int, str] = {}

logging.basicConfig(level=logging.INFO)


def is_authorized(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id == ALLOWED_USER_ID)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    uid = update.effective_user.id
    persona = user_personas.get(uid, "kris")
    await update.message.reply_text(
        f"Gotowe. Aktywna osoba: {persona.upper()}.\n"
        "Komendy: /persona kris | /persona jenny | /status"
    )


async def set_persona(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    if not context.args or context.args[0].lower() not in PERSONAS:
        await update.message.reply_text("Użycie: /persona kris lub /persona jenny")
        return
    persona = context.args[0].lower()
    user_personas[update.effective_user.id] = persona
    await update.message.reply_text(f"Przełączono na: {persona.upper()}.")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    uid = update.effective_user.id
    await update.message.reply_text(f"ID: {uid} | Osoba: {user_personas.get(uid, 'kris')}")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update) or not update.message or not update.message.text:
        return
    uid = update.effective_user.id
    persona = user_personas.get(uid, "kris")
    await update.message.reply_text(f"[{persona.upper()}] Odebrałem: {update.message.text}")


def main() -> None:
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("persona", set_persona))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling()


if __name__ == "__main__":
    main()
