"""YouTube Data API: upload come PRIVATO (progetto non verificato) e modifica metadati."""
import time

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials

from .util import CATEGORIES, env

SCOPES = ["https://www.googleapis.com/auth/youtube"]
# Dopo un eventuale audit YouTube potrai impostare la variabile repo YT_PRIVACY=public (o unlisted) e il bot pubblicherà da solo.
PRIVACY = env("YT_PRIVACY", "private") if env("YT_PRIVACY", "private") in ("private", "unlisted", "public") else "private"
PRIVACY_LABEL = {"private": "privato", "unlisted": "non in elenco", "public": "pubblico"}[PRIVACY]


def _service():
    creds = Credentials(
        None, refresh_token=env("YT_REFRESH_TOKEN"), token_uri="https://oauth2.googleapis.com/token",
        client_id=env("YT_CLIENT_ID"), client_secret=env("YT_CLIENT_SECRET"), scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def explain(e: Exception) -> str:
    s = str(e)
    if "invalid_grant" in s:
        return "token YouTube scaduto/revocato: rigenera YT_REFRESH_TOKEN (e metti la schermata di consenso OAuth «In produzione»)"
    if isinstance(e, HttpError) and "quota" in s.lower():
        return "quota giornaliera YouTube esaurita (circa 6 upload al giorno), riprova domani"
    return s[:300]


def upload(path: str, title: str, description: str, tags: list[str], category: str) -> str:
    body = {
        "snippet": {"title": title, "description": description, "tags": tags,
                    "categoryId": CATEGORIES.get(category, "24")},
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True)
    req = _service().videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk(num_retries=5)  # riprova da sola su errori di rete/5xx
    return resp["id"]


def get_snippet(video_id: str) -> dict:
    items = _service().videos().list(part="snippet", id=video_id).execute().get("items", [])
    if not items:
        raise RuntimeError("video non trovato sul tuo canale")
    return items[0]["snippet"]


def update(video_id: str, snippet: dict, title: str, description: str, tags: list[str], category: str) -> None:
    snippet = dict(snippet)
    snippet.update(title=title, description=description, tags=tags,
                   categoryId=CATEGORIES.get(category, snippet.get("categoryId", "24")))
    _service().videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()


def studio_link(video_id: str) -> str:
    return f"https://studio.youtube.com/video/{video_id}/edit"


def check(video_id: str, wait: int = 75) -> tuple[str, str]:
    """Aspetta l'esito dell'elaborazione di YouTube: ('processed'|'uploaded'|'failed'|'rejected'|'deleted', motivo)."""
    svc, end = _service(), time.time() + wait
    while True:
        items = svc.videos().list(part="status", id=video_id).execute().get("items", [])
        st = items[0]["status"] if items else {}
        up = st.get("uploadStatus", "uploaded")
        if up in ("processed", "failed", "rejected", "deleted"):
            return up, st.get("rejectionReason") or st.get("failureReason") or ""
        if time.time() > end:
            return "uploaded", ""
        time.sleep(8)


def channel_title() -> str:
    items = _service().channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items:
        raise RuntimeError("questo account Google non ha un canale YouTube")
    return items[0]["snippet"]["title"]
