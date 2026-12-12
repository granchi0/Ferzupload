"""Funzioni di supporto: ambiente, ffprobe, pulizia testi, stato sul Worker."""
import json
import os
import re
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Europe/Rome")
CATEGORIES = {
    "gaming": "20", "entertainment": "24", "comedy": "23", "people": "22", "education": "27",
    "howto": "26", "music": "10", "sports": "17", "science": "28", "news": "25",
    "film": "1", "pets": "15", "travel": "19",
}


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def now_rome() -> datetime:
    return datetime.now(TZ)


# ---------- video ----------
def probe(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = rot or int((v.get("tags") or {}).get("rotate", 0) or 0)
    if abs(rot) in (90, 270):
        w, h = h, w
    dur = float(data.get("format", {}).get("duration") or v.get("duration") or 0)
    return {"width": w, "height": h, "duration": dur, "vertical": h > w, "size": os.path.getsize(path)}


def shrink_for_ai(path: str, out: str) -> str:
    """Per file grandi: versione leggera (480p) solo per l'analisi dell'AI."""
    subprocess.run(
        ["ffmpeg", "-y", "-i", path, "-vf", "scale=-2:480", "-c:v", "libx264", "-crf", "32",
         "-preset", "veryfast", "-c:a", "aac", "-b:a", "64k", out],
        check=True, capture_output=True,
    )
    return out


# ---------- pulizia testi ----------
def norm_tag(t: str) -> str:
    return re.sub(r"[^\w]", "", t.lstrip("#").replace(" ", ""), flags=re.UNICODE)


def clean_title(t: str, limit: int = 100) -> str:
    t = re.sub(r"[<>]", "", re.sub(r"<[^>]*>", "", (t or "").strip().replace("\n", " ")))
    t = re.sub(r"\s+", " ", t)
    if len(t) <= limit:
        return t or "Nuovo video"
    cut = t[:limit].rsplit(" ", 1)[0]
    return cut or t[:limit]


def hashtags(tags: list[str], n: int) -> list[str]:
    out, seen = [], set()
    for t in tags:
        t = norm_tag(t)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append("#" + t)
    return out[:n]


def clean_tags(tags: list[str], budget: int = 450) -> list[str]:
    out, total = [], 0
    seen = set()
    for t in tags:
        t = re.sub(r"[<>]", "", t.lstrip("#").strip())
        if not t or t.lower() in seen or len(t) > 30:
            continue
        if total + len(t) + 1 > budget:
            break
        seen.add(t.lower())
        out.append(t)
        total += len(t) + 1
    return out


def clean_description(desc: str, tags: list[str], is_short: bool) -> str:
    """Testo breve + hashtag in coda. I primi 3 compaiono sopra il titolo, quindi i più rilevanti vanno per primi;
    #Shorts va in fondo (serve alla classificazione, non agli spettatori)."""
    desc = re.sub(r"[<>]", "", re.sub(r"<[^>]*>", "", (desc or "").strip()))
    desc = re.sub(r"(?:\s*#\w+)+\s*$", "", desc).strip()
    hs = [h for h in hashtags(tags, 4) if h.lower() != "#shorts"]
    if is_short:
        hs.append("#Shorts")
    return (desc + ("\n\n" + " ".join(hs[:5]) if hs else ""))[:4900]


def clean_tt_caption(cap: str, tags: list[str]) -> str:
    cap = (cap or "").strip()
    cap = re.sub(r"(?:\s*#\w+)+\s*$", "", cap).strip()
    line = " ".join(hashtags(tags, 5))
    return (cap + ("\n\n" + line if line else ""))[:2000]


# ---------- Worker (stato + promemoria) ----------
def _wh():
    return {"X-Internal-Secret": env("INTERNAL_SECRET")}


def state_get(key: str) -> str:
    base = env("WORKER_URL").rstrip("/")
    if not base:
        return ""
    r = requests.get(f"{base}/internal/state/{key}", headers=_wh(), timeout=20)
    return r.text.strip() if r.ok else ""


def state_put(key: str, value: str) -> None:
    base = env("WORKER_URL").rstrip("/")
    if base:
        requests.put(f"{base}/internal/state/{key}", data=value, headers=_wh(), timeout=20).raise_for_status()


def schedule_reminder(payload: dict) -> None:
    base = env("WORKER_URL").rstrip("/")
    requests.post(f"{base}/internal/schedule", json=payload, headers=_wh(), timeout=20).raise_for_status()
