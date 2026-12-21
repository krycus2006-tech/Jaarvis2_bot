import json
import logging
import os
import tempfile
from pathlib import Path
import edge_tts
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
    "kris": {
        "prompt": (
            "Jesteś Kris — spokojny, konkretny osobisty agent AI i powiernik. "
            "Odpowiadasz po polsku, rzeczowo, bez znaków gwiazdek ani formatowania Markdown."
        ),
        "voice": "pl-PL-MarekNeural",
    },
    "jenny": {
        "prompt": (
            "Jesteś Jenny — uważna, błyskotliwa osobista agentka AI i powierniczka. "
            "Odpowiadasz po polsku, ciepło, z wyczuciem, bez znaków gwiazdek ani formatowania Markdown."
        ),
        "voice": "pl-PL-ZofiaNeural",
    },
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


async def synthesize_voice(text: str, voice_name: str, output_path: str) -> None:
    clean_text = text.replace("*", "").replace("#", "")[:1500]
    communicate = edge_tts.Communicate(clean_text, voice=voice_name)
    await communicate.save(output_path)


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
    cfg = PERSONAS[persona]
    prompt_text = update.message.text

    if not gemini_client:
        await update.message.reply_text(f"[{persona.upper()}] Brak GEMINI_API_KEY.")
        return

    try:
        response = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt_text,
            config={"system_instruction": cfg["prompt"]},
        )
        reply = (response.text or "").strip() or "Nie udało się wygenerować odpowiedzi."
    except Exception as exc:
        logging.exception("Błąd Gemini API")
        await update.message.reply_text(f"[{persona.upper()}] Błąd modelu AI: {exc}")
        return

    await update.message.reply_text(f"[{persona.upper()}] {reply}")

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp_path = tmp.name
        await synthesize_voice(reply, cfg["voice"], tmp_path)
        with open(tmp_path, "rb") as audio_file:
            await update.message.reply_voice(voice=audio_file)
    except Exception as exc:
        logging.exception("Błąd generowania głosu")
        await update.message.reply_text(f"Nie udało się wygenerować dźwięku: {exc}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


def main() -> None:
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("persona", set_persona))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling()


if __name__ == "__main__":
    main()
