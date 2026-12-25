# bot.py
import asyncio
import io
import logging
import os
from pathlib import Path

import aiohttp
from aiohttp import web
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole
from telethon import TelegramClient, events
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession
from telethon.tl.functions.account import UpdateUsernameRequest
from telethon.tl.functions.channels import CreateChannelRequest, JoinChannelRequest
from telethon.tl.functions.photos import UploadProfilePhotoRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("userbot")

# ─── ENV ─────────────────────────────────────────────────────────────────────
BOT_TOKEN = os.environ["BOT_TOKEN"]                    # токен от @BotFather
TG_API_ID = int(os.environ["TG_API_ID"])               # my.telegram.org/apps
TG_API_HASH = os.environ["TG_API_HASH"]                # my.telegram.org/apps
GIGACHAT_CREDENTIALS = os.environ["GIGACHAT_CREDENTIALS"]
GIGACHAT_SCOPE = os.environ.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
GIGACHAT_MODEL = os.environ.get("GIGACHAT_MODEL", "GigaChat")
SYSTEM_PROMPT = os.environ.get("SYSTEM_PROMPT", "Ты — уверенный, дерзкий ассистент.")
PORT = int(os.environ.get("PORT", 10000))
ALLOWED_USERS = {int(x) for x in os.environ.get("ALLOWED_USERS", "").split(",") if x.strip()}

SESSION_FILE = Path("session.txt")

# ─── GigaChat (клиент создаём на каждый запрос — обходит проблему
#     «через 15 минут перестаёт работать», токен всегда свежий) ───────────────
async def ask_gigachat(user_text: str) -> str:
    def _call():
        with GigaChat(
            credentials=GIGACHAT_CREDENTIALS,
            scope=GIGACHAT_SCOPE,
            model=GIGACHAT_MODEL,
            verify_ssl_certs=False,
        ) as g:
            chat = Chat(messages=[
                Messages(role=MessagesRole.SYSTEM, content=SYSTEM_PROMPT),
                Messages(role=MessagesRole.USER, content=user_text),
            ])
            return g.chat(chat).choices[0].message.content
    return await asyncio.to_thread(_call)

async def download_image(url: str) -> bytes:
    async with aiohttp.ClientSession() as s:
        async with s.get(url, timeout=aiohttp.ClientTimeout(total=30)) as r:
            r.raise_for_status()
            return await r.read()

# ─── state ───────────────────────────────────────────────────────────────────
login_states: dict[int, dict] = {}
userbot: TelegramClient | None = None
our_sent_ids: set[int] = set()

auth_bot = TelegramClient("auth_bot", TG_API_ID, TG_API_HASH)

# ─── userbot handler (команды шлются в Saved Messages) ───────────────────────
async def register_userbot_handlers(ub: TelegramClient):
    @ub.on(events.NewMessage)
    async def ub_handler(event):
        me = await ub.get_me()
        if not (event.is_private and event.chat_id == me.id):
            return
        # защита от петли: пропускаем сообщения, которые мы сами отправили
        if event.id in our_sent_ids:
            our_sent_ids.discard(event.id)
            return

        text = (event.raw_text or "").strip()
        if not text:
            return

        if text.startswith("!"):
            parts = text.split(maxsplit=2)
            cmd = parts[0].lower()
            try:
                if cmd == "!avatar" and len(parts) >= 2:
                    data = await download_image(parts[1])
                    f = io.BytesIO(data); f.name = "avatar.jpg"
                    await ub(UploadProfilePhotoRequest(await ub.upload_file(f)))
                    resp = "Аватарка обновлена."
                elif cmd == "!nick" and len(parts) >= 2:
                    await ub(UpdateUsernameRequest(parts[1]))
                    resp = f"Ник: @{parts[1]}"
                elif cmd == "!join" and len(parts) >= 2:
                    entity = await ub.get_entity(parts[1])
                    await ub(JoinChannelRequest(entity))
                    resp = f"Подписка: {parts[1]}"
                elif cmd == "!create_channel" and len(parts) >= 2:
                    title = parts[1]
                    about = parts[2] if len(parts) > 2 else ""
                    r = await ub