"""Telegram: messaggi e download del video (Bot API, con ripiego MTProto per file > 20 MB)."""
import asyncio
import html

import requests

from .util import env

LIMIT_BOT_API = 20 * 1024 * 1024


def _url(method: str) -> str:
    return f"https://api.telegram.org/bot{env('TELEGRAM_TOKEN')}/{method}"


def esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def say(chat_id, text: str, reply_to=None) -> None:
    for i in range(0, len(text), 4000):
        body = {"chat_id": chat_id, "text": text[i:i + 4000], "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_to and i == 0:
            body["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        requests.post(_url("sendMessage"), json=body, timeout=30)


def _download_bot_api(file_id: str, dest: str) -> None:
    r = requests.get(_url("getFile"), params={"file_id": file_id}, timeout=30).json()
    if not r.get("ok"):
        raise RuntimeError(r.get("description", "getFile fallito"))
    path = r["result"]["file_path"]
    with requests.get(f"https://api.telegram.org/file/bot{env('TELEGRAM_TOKEN')}/{path}", stream=True, timeout=120) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(1 << 20):
                f.write(chunk)


def _download_mtproto(file_id: str, dest: str) -> None:
    """File grandi: Telethon con login da bot, partendo dal file_id della Bot API (richiede TG_API_ID/TG_API_HASH)."""
    from telethon import TelegramClient, utils
    from telethon.sessions import StringSession

    api_id, api_hash = env("TG_API_ID"), env("TG_API_HASH")
    if not (api_id and api_hash):
        raise RuntimeError("file oltre 20 MB: servono TG_API_ID e TG_API_HASH (my.telegram.org) oppure comprimi il video")

    async def run():
        client = TelegramClient(StringSession(), int(api_id), api_hash)
        await client.start(bot_token=env("TELEGRAM_TOKEN"))
        try:
            media = utils.resolve_bot_file_id(file_id)
            if media is None:
                raise RuntimeError("file_id non risolvibile")
            await client.download_media(media, file=dest)
        finally:
            await client.disconnect()

    asyncio.run(run())


def download(file_id: str, size: int, dest: str) -> None:
    if size and size > LIMIT_BOT_API:
        return _download_mtproto(file_id, dest)
    try:
        _download_bot_api(file_id, dest)
    except Exception as e:
        if "too big" in str(e).lower():
            return _download_mtproto(file_id, dest)
        raise
