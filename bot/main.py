"""Orchestrazione: eseguito da GitHub Actions per ogni evento (video | edit)."""
import json
import os
import sys
import tempfile
import traceback
from datetime import datetime, timedelta

from . import ai, tg, tt, yt
from .util import (TZ, clean_description, clean_tags, clean_title, clean_tt_caption, env, now_rome,
                   probe, schedule_reminder, shrink_for_ai)

E = tg.esc

# Orari consigliati se non ne indichi uno (ora di Roma). Sintesi di studi pubblici su milioni di post:
# TikTok: picco serale 18-21 con massimo alle 20; YouTube Shorts: fascia tardo pomeriggio/prima serata.
# Gli studi non concordano al 100%: sono un punto di partenza, poi vale quello che dicono le tue statistiche.
SLOTS = {"youtube": (18, 0), "tiktok": (20, 0)}
NAMES = {"youtube": "YouTube", "tiktok": "TikTok"}
OK, WARN, FAIL = "✅", "⚠️", "❌"


def next_slot(hour: int, minute: int, lead_min: int = 30) -> datetime:
    n = now_rome()
    d = n.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return d if d > n + timedelta(minutes=lead_min) else d + timedelta(days=1)


def fmt(d: datetime) -> str:
    d = d.astimezone(TZ)
    today = now_rome().date()
    day = "oggi" if d.date() == today else "domani" if d.date() == today + timedelta(days=1) else d.strftime("%d/%m")
    return f"{day} alle {d.strftime('%H:%M')}"


def parse_when(plan: ai.Plan):
    if plan.when != "schedule" or not plan.schedule_iso:
        return None, ""
    try:
        due = datetime.fromisoformat(plan.schedule_iso)
        if due.tzinfo is None:
            due = due.replace(tzinfo=TZ)
    except ValueError:
        return None, "orario non compreso: ti consiglio io quello migliore"
    if due <= now_rome():
        return None, "l'orario era già passato: ti consiglio io quello migliore"
    return due, ""


def remind(chat, due: datetime, file_id: str, note: str, yt_link: str, tiktok: str) -> str:
    try:
        schedule_reminder({"chat_id": chat, "due_ms": int(due.timestamp() * 1000), "file_id": file_id,
                           "note": note, "yt_link": yt_link, "tiktok": tiktok})
        return ""
    except Exception as e:
        return f"promemoria non salvato ({str(e)[:100]})"


def handle_video(p: dict) -> None:
    chat, reply = p["chat_id"], p["message_id"]
    user_text = p.get("caption", "")
    tmp = tempfile.mkdtemp(prefix="vid_")
    ext = os.path.splitext(p.get("file_name") or "")[1].lower()
    path = os.path.join(tmp, "video" + (ext if ext in (".mp4", ".mov", ".webm", ".mkv", ".m4v") else ".mp4"))

    tg.download(p["file_id"], int(p.get("file_size") or 0), path)
    info = probe(path)

    # --- AI (con ripiego a regole se Gemini non risponde) ---
    try:
        ai_path = shrink_for_ai(path, os.path.join(tmp, "ai.mp4")) if info["size"] > 100 * 1024 * 1024 else path
        plan = ai.plan_from_video(ai_path, user_text, info)
    except Exception as e:
        print("AI error:", e, file=sys.stderr)
        plan = ai.fallback_plan(user_text)

    is_short = info["vertical"] and info["duration"] <= 180
    yt_tags = clean_tags(plan.youtube.tags)
    y_title = clean_title(plan.youtube.title)
    y_desc = clean_description(plan.youtube.description, plan.youtube.hashtags, is_short)
    tt_caption = clean_tt_caption(plan.tiktok.caption, plan.tiktok.hashtags)

    # --- quando pubblicare ---
    due, when_note = parse_when(plan)
    slots = {}  # piattaforma -> orario
    if due:
        slots = {pl: due for pl in plan.platforms}
    elif plan.when != "now" or when_note:
        slots = {pl: next_slot(*SLOTS[pl]) for pl in plan.platforms}
    suggested = bool(slots) and not due

    results = []  # (emoji, riga)
    yt_link = ""

    # --- YouTube ---
    if "youtube" in plan.platforms:
        try:
            vid = yt.upload(path, y_title, y_desc, yt_tags, plan.youtube.category)
            yt_link = yt.studio_link(vid)
            state, why = yt.check(vid)  # l'upload riuscito non basta: aspetto che YouTube lo accetti
            if state in ("failed", "rejected", "deleted"):
                results.append((FAIL, f"YouTube: video non accettato ({state}{': ' + why if why else ''})"))
            else:
                when = f"\n🕒 Orario consigliato per pubblicarlo: <b>{fmt(slots['youtube'])}</b>" if suggested else ""
                todo = "pronto da pubblicare" if yt.PRIVACY == "private" else "già online"
                tg.say(chat, f"▶️ <b>YouTube</b> — caricato come <b>{yt.PRIVACY_LABEL}</b>, {todo}\n"
                             f"<b>{E(y_title)}</b>\n{E(yt_link)}{when}\n\n"
                             f"Per correggere i testi <b>rispondi a questo messaggio</b> dicendo cosa cambiare.\nyt:{vid}", reply)
                results.append((OK, f"YouTube: {'elaborato' if state == 'processed' else 'in elaborazione'} "
                                    f"({yt.PRIVACY_LABEL}, titolo e descrizione pronti)"))
        except Exception as e:
            results.append((FAIL, f"YouTube: {yt.explain(e)}"))

    # --- TikTok ---
    if "tiktok" in plan.platforms:
        drafted, detail = False, ""
        if tt.configured():
            try:
                status = tt.upload_draft(path, info["size"])
                drafted = True
                detail = "Video nelle bozze: apri TikTok, Posta in arrivo, tocca la notifica e incolla la didascalia."
                if status not in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
                    detail += " (TikTok lo sta ancora elaborando: può comparire tra qualche minuto)"
            except Exception as e:
                detail = f"Bozza via API non riuscita ({str(e)[:140]}): usa il video che mi hai mandato."
        else:
            detail = "Upload via API non configurato: usa il video che mi hai mandato."
        when = f"\n🕒 Orario consigliato per pubblicarlo: <b>{fmt(slots['tiktok'])}</b>" if suggested else ""
        tg.say(chat, f"🎵 <b>TikTok</b> — didascalia (tocca per copiare)\n<code>{E(tt_caption)}</code>\n\n{E(detail)}{when}", reply)
        results.append((OK, "TikTok: video nelle bozze") if drafted
                       else (WARN, "TikTok: da fare a mano (video e didascalia pronti)"))

    # --- promemoria ---
    notes = [when_note] if when_note else []
    if "youtube" in plan.platforms and not is_short:
        notes.append("ℹ️ Video orizzontale o oltre 3 minuti: su YouTube sarà un video normale, non uno Short.")
    if slots:
        if due:  # un solo promemoria con tutto
            err = remind(chat, due, p["file_id"] if "tiktok" in plan.platforms else "", plan.summary, yt_link,
                         tt_caption if "tiktok" in plan.platforms else "")
            notes.append(f"Ti scrivo {fmt(due)} per pubblicare (±5 min)." if not err else err)
        else:  # uno per piattaforma, ciascuno al suo orario migliore
            for pl, d in slots.items():
                err = remind(chat, d, p["file_id"] if pl == "tiktok" else "", f"{NAMES[pl]}: orario consigliato",
                             yt_link if pl == "youtube" else "", tt_caption if pl == "tiktok" else "")
                notes.append(f"Promemoria {NAMES[pl]} {fmt(d)} (±5 min)." if not err else err)
            notes.append("Vuoi pubblicare subito? Scrivi «ora» nella didascalia.")

    # --- messaggio finale: esito chiaro ---
    states = [r[0] for r in results]
    head = (f"{FAIL} <b>Caricamento fallito</b>" if all(s == FAIL for s in states)
            else f"{OK} <b>Caricamento riuscito</b>" if all(s == OK for s in states)
            else f"{WARN} <b>Riuscito in parte</b>")
    body = "\n".join(f"{e} {E(t)}" for e, t in results)
    extra = "\n".join(E(n) for n in notes)
    kw = f"\n🔎 Parola chiave: <i>{E(plan.keyword)}</i> (ripetila anche a voce o a schermo nei prossimi video)" if plan.keyword else ""
    tip = f"\n💡 {E(plan.tip)}" if getattr(plan, "tip", "") else ""
    tg.say(chat, f"{head}\n{body}\n\n🧠 {E(plan.summary)}{kw}{tip}" + (f"\n\n{extra}" if extra else ""), reply)
    if all(s == FAIL for s in states):
        sys.exit(1)  # l'Action risulta rossa: visibile anche su GitHub


def handle_edit(p: dict) -> None:
    chat, reply = p["chat_id"], p["message_id"]
    snip = yt.get_snippet(p["video_id"])
    cur = {"title": snip.get("title", ""), "description": snip.get("description", ""), "tags": snip.get("tags", [])}
    res = ai.edit_texts(cur, p["instruction"])
    tags = clean_tags(res.youtube.tags)
    title = clean_title(res.youtube.title)
    desc = clean_description(res.youtube.description, res.youtube.hashtags, "#shorts" in cur["description"].lower())
    yt.update(p["video_id"], snip, title, desc, tags, res.youtube.category)
    cap = clean_tt_caption(res.tiktok.caption, res.tiktok.hashtags)
    tg.say(chat, f"{OK} <b>YouTube aggiornato</b>: {E(res.summary)}\n\n<b>{E(title)}</b>\n\n"
                 f"🎵 Didascalia TikTok aggiornata:\n<code>{E(cap)}</code>\n\nyt:{p['video_id']}", reply)


def handle_check(p: dict) -> None:
    """/stato: verifica ogni collegamento e dice cosa fare se qualcosa non va."""
    import requests
    rows = []
    try:
        client = ai._client()  # tenuto in variabile: altrimenti la connessione si chiude prima di leggere l'elenco
        list(client.models.list())
        rows.append((OK, f"Gemini: chiave valida, modello in uso {ai.models()[0]}"))
    except Exception as e:
        rows.append((FAIL, f"Gemini: {str(e)[:140]} → controlla GEMINI_API_KEY"))
    try:
        rows.append((OK, f"YouTube: collegato al canale «{yt.channel_title()}» (upload come {yt.PRIVACY_LABEL})"))
    except Exception as e:
        rows.append((FAIL, f"YouTube: {yt.explain(e)}"))
    base = env("WORKER_URL").rstrip("/")
    try:
        code = requests.get(f"{base}/internal/state/tt_refresh", headers={"X-Internal-Secret": env("INTERNAL_SECRET")}, timeout=20).status_code
        rows.append((OK, "Server Cloudflare: raggiungibile") if code == 200 else
                    (FAIL, f"Server Cloudflare: risposta {code} → INTERNAL_SECRET diverso tra Worker e GitHub?"))
    except Exception as e:
        rows.append((FAIL, f"Server Cloudflare: {str(e)[:100]} → controlla WORKER_URL"))
    if tt.configured():
        try:
            tt.check()
            rows.append((OK, "TikTok API: token valido (bozze attive)"))
        except Exception as e:
            rows.append((WARN, f"TikTok API: {str(e)[:120]} → il bot userà la didascalia da copiare"))
    else:
        rows.append((WARN, "TikTok API: non configurata (facoltativa): il bot ti manda la didascalia da copiare"))
    bad = any(r[0] == FAIL for r in rows)
    head = f"{FAIL} <b>Qualcosa non va</b>" if bad else f"{OK} <b>Tutto funziona</b>"
    tg.say(p["chat_id"], head + "\n" + "\n".join(f"{e} {E(t)}" for e, t in rows) +
           ("" if bad else "\n\nMandami un video quando vuoi."), p.get("message_id"))


def main() -> None:
    p = json.loads(os.environ["PAYLOAD"])
    try:
        {"video": handle_video, "edit": handle_edit, "check": handle_check}[os.environ["EVENT_TYPE"]](p)
    except SystemExit:
        raise
    except Exception as e:
        traceback.print_exc()
        tg.say(p["chat_id"], f"{FAIL} Errore: {E(str(e)[:300])}\n{E(env('RUN_URL'))}", p.get("message_id"))
        sys.exit(1)


if __name__ == "__main__":
    main()
