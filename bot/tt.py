"""TikTok Content Posting API, modalità UPLOAD: il video arriva nella inbox/bozze dell'app, lo pubblichi tu.
Se l'app non è abilitata o manca il token, solleva un errore e main.py ripiega sul testo da copiare."""
import time

import requests

from .util import env, state_get, state_put

API = "https://open.tiktokapis.com"
MB = 1024 * 1024


def configured() -> bool:
    return bool(env("TT_CLIENT_KEY") and env("TT_CLIENT_SECRET") and (env("TT_REFRESH_TOKEN") or state_get("tt_refresh")))


def _access_token() -> str:
    refresh = state_get("tt_refresh") or env("TT_REFRESH_TOKEN")
    r = requests.post(
        f"{API}/v2/oauth/token/",
        data={"client_key": env("TT_CLIENT_KEY"), "client_secret": env("TT_CLIENT_SECRET"),
              "grant_type": "refresh_token", "refresh_token": refresh},
        headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30,
    ).json()
    if "access_token" not in r:
        raise RuntimeError(f"token TikTok non rinnovabile: {r.get('error_description') or r}")
    if r.get("refresh_token"):
        state_put("tt_refresh", r["refresh_token"])  # il refresh token può cambiare a ogni rinnovo
    return r["access_token"]


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) secondo le regole TikTok: file <=64MB in un colpo solo,
    altrimenti blocchi da 32MB e l'ultimo assorbe il resto."""
    if size <= 64 * MB:
        return size, 1
    chunk = 32 * MB
    return chunk, size // chunk


def upload_draft(path: str, size: int) -> str:
    token = _access_token()
    chunk, total = chunk_plan(size)
    init = requests.post(
        f"{API}/v2/post/publish/inbox/video/init/",
        json={"source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": total}},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}, timeout=30,
    ).json()
    if init.get("error", {}).get("code") != "ok":
        raise RuntimeError(f"{init.get('error', {}).get('code')}: {init.get('error', {}).get('message', '')}")
    url, pid = init["data"]["upload_url"], init["data"]["publish_id"]

    with open(path, "rb") as f:
        for i in range(total):
            start = i * chunk
            end = size if i == total - 1 else start + chunk
            data = f.read(end - start)
            r = requests.put(
                url, data=data, timeout=300,
                headers={"Content-Type": "video/mp4", "Content-Length": str(len(data)),
                         "Content-Range": f"bytes {start}-{end - 1}/{size}"},
            )
            if r.status_code not in (200, 201, 206):
                raise RuntimeError(f"upload chunk {i + 1}/{total} fallito ({r.status_code})")

    status = ""
    for _ in range(12):
        time.sleep(5)
        s = requests.post(
            f"{API}/v2/post/publish/status/fetch/", json={"publish_id": pid},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}, timeout=30,
        ).json()
        status = s.get("data", {}).get("status", "")
        if status in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            return status
        if status == "FAILED":
            raise RuntimeError(s["data"].get("fail_reason", "FAILED"))
    return status or "PROCESSING_DOWNLOAD"


def check() -> None:
    _access_token()  # solleva errore se il token non è rinnovabile
