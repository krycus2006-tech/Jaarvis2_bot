import json
import logging
import os
import tempfile
from pathlib import Path
import edge_tts
from dotenv import load_dotenv
from google import genai
from google.genai import types
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

load_dotenv()

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_USER_ID = int(os.environ["ALLOWED_USER_ID"])
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

STATE_FILE = Path("persona_state.json")
MAX_HISTORY_MESSAGES = 16  # 8 par (użytkownik + asystent) na osobę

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


def default_user_state() -> dict:
    return {"persona": "kris", "voice": True}


def load_user_states() -> dict[int, dict]:
    if not STATE_FILE.exists():
        return {}
    try:
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        states: dict[int, dict] = {}
        for k, v in raw.items():
            uid = int(k)
            if isinstance(v, str):
                persona = v if v in PERSONAS else "kris"
                states[uid] = {"persona": persona, "voice": True}
            elif isinstance(v, dict):
                persona = v.get("persona") if v.get("persona") in PERSONAS else "kris"
                voice = bool(v.get("voice", True))
                states[uid] = {"persona": persona, "voice": voice}
        return states
    except Exception:
        return {}


def save_user_states(data: dict[int, dict]) -> None:
    STATE_FILE.write_text(
        json.dumps({str(k): v for k, v in data.items()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


user_states: dict[int, dict] = load_user_states()
# Struktura: chat_history[uid][persona] = [{"role": "user"|"model", "text": "..."}]
chat_history: dict[int, dict[str, list[dict[str, str]]]] = {}


def get_state(uid: int) -> dict:
    if uid not in user_states:
        user_states[uid] = default_user_state()
    return user_states[uid]


def get_history(uid: int, persona: str) -> list[dict[str, str]]:
    user_hist = chat_history.setdefault(uid, {})
    return user_hist.setdefault(persona, [])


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
    state = get_state(uid)
    voice_label = "ON" if state["voice"] else "OFF"
    await update.message.reply_text(
        f"Gotowe. Aktywna osoba: {state['persona'].upper()} | Głos: {voice_label}.\n"
        "Komendy: /persona kris | /persona jenny | /voice [on|off] | /reset | /status"
    )


async def set_persona(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    if not context.args or context.args[0].lower() not in PERSONAS:
        await update.message.reply_text("Użycie: /persona kris lub /persona jenny")
        return
    persona = context.args[0].lower()
    uid = update.effective_user.id
    state = get_state(uid)
    state["persona"] = persona
    save_user_states(user_states)
    await update.message.reply_text(f"Przełączono na: {persona.upper()}.")


async def toggle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    uid = update.effective_user.id
    state = get_state(uid)

    if not context.args:
        state["voice"] = not state["voice"]
    else:
        arg = context.args[0].lower()
        if arg in ("on", "wl", "włącz", "1", "true"):
            state["voice"] = True
        elif arg in ("off", "wyl", "wyłącz", "0", "false"):
            state["voice"] = False
        else:
            await update.message.reply_text("Użycie: /voice [on|off]")
            return

    save_user_states(user_states)
    voice_label = "WŁĄCZONY (ON)" if state["voice"] else "WYŁĄCZONY (OFF)"
    await update.message.reply_text(f"Głos: {voice_label}.")


async def reset_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    uid = update.effective_user.id
    state = get_state(uid)
    persona = state["persona"]
    chat_history.setdefault(uid, {})[persona] = []
    await update.message.reply_text(f"Wyczyszczono pamięć rozmowy dla: {persona.upper()}.")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    uid = update.effective_user.id
    state = get_state(uid)
    persona = state["persona"]
    voice_label = "ON" if state["voice"] else "OFF"
    hist_count = len(get_history(uid, persona))
    await update.message.reply_text(
        f"ID: {uid} | Osoba: {persona} | Głos: {voice_label} | Wiadomości w pamięci: {hist_count}"
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update) or not update.message or not update.message.text:
        return
    uid = update.effective_user.id
    state = get_state(uid)
    persona = state["persona"]
    cfg = PERSONAS[persona]
    prompt_text = update.message.text

    if not gemini_client:
        await update.message.reply_text(f"[{persona.upper()}] Brak GEMINI_API_KEY.")
        return

    history = get_history(uid, persona)
    contents = [
        types.Content(
            role=item["role"],
            parts=[types.Part.from_text(text=item["text"])],
        )
        for item in history
    ]
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=prompt_text)],
        )
    )

    try:
        response = gemini_client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(system_instruction=cfg["prompt"]),
        )
        reply = (response.text or "").strip() or "Nie udało się wygenerować odpowiedzi."
    except Exception as exc:
        logging.exception("Błąd Gemini API")
        await update.message.reply_text(f"[{persona.upper()}] Błąd modelu AI: {exc}")
        return

    history.append({"role": "user", "text": prompt_text})
    history.append({"role": "model", "text": reply})
    if len(history) > MAX_HISTORY_MESSAGES:
        del history[:-MAX_HISTORY_MESSAGES]

    await update.message.reply_text(f"[{persona.upper()}] {reply}")

    if not state["voice"]:
        return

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
    app.add_handler(CommandHandler("voice", toggle_voice))
    app.add_handler(CommandHandler("reset", reset_history))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling()


if __name__ == "__main__":
    main()
