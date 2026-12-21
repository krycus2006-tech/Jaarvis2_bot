import json
import logging
import os
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_USER_ID = int(os.environ["ALLOWED_USER_ID"])
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

STATE_FILE = Path("persona_state.json")

PERSONAS = {
    "kris": (
        "Jesteś Kris — spokojny, konkretny osobisty agent AI i powiernik. "
        "Odpowiadasz po polsku, rzeczowo i bez zbędnego lania wody."
    ),
    "jenny": (
        "Jesteś Jenny — uważna, błyskotliwa osobista agentka AI i powierniczka. "
        "Odpowiadasz po polsku, ciepło i z wyczuciem."
    ),
}

logging.basicConfig(level=logging.INFO)
gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


def load_personas() -> dict[int, str]:
    if not STATE_FILE.exists():
        return {}
    try:
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return {int(k): str(v) for k, v in raw.items() if str(v) in PERSONAS}
    except Exception:
        return {}


def save_personas(data: dict[int, str]) -> None:
    STATE_FILE.write_text(
        json.dumps({str(k): v for k, v in data.items()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


user_personas: dict[int, str] = load_personas()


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
    uid = update.effective_user.id
    user_personas[uid] = persona
    save_personas(user_personas)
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
    prompt_text = update.message.text

    if not gemini_client:
        await update.message.reply_text(
            f"[{persona.upper()}] Brak GEMINI_API_KEY. Odebrałem: {prompt_text}"
        )
        return

    try:
        response = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt_text,
            config={"system_instruction": PERSONAS[persona]},
        )
        reply = (response.text or "").strip() or "Nie udało się wygenerować odpowiedzi."
    except Exception as exc:
        logging.exception("Błąd Gemini API")
        reply = f"Błąd modelu AI: {exc}"

    await update.message.reply_text(f"[{persona.upper()}] {reply}")


def main() -> None:
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("persona", set_persona))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling()


if __name__ == "__main__":
    main()
