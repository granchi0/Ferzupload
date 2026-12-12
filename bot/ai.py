"""Gemini: guarda il video, capisce la richiesta (anche scritta male) e scrive i testi ottimizzati per la scoperta."""
import re
import time
from typing import Literal

from google import genai
from google.genai import types
from pydantic import BaseModel

from .util import CATEGORIES, env, now_rome

# I modelli si scoprono da soli: si chiede a Google l'elenco reale e si usano i Flash stabili più recenti.
# Se l'elenco non è raggiungibile, valgono questi di ripiego. GEMINI_MODEL (facoltativo) passa davanti a tutti.
FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-2.5-flash"]
_cache: list[str] = []


def discover() -> list[str]:
    """Flash stabili (niente lite/preview/tts...) ordinati dal più nuovo; il primo disponibile viene usato."""
    found = []
    client = _client()  # va tenuto in una variabile: se viene scartato, la libreria chiude la connessione a metà elenco
    try:
        for m in client.models.list():
            n = (m.name or "").removeprefix("models/")
            mt = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash", n)
            acts = getattr(m, "supported_actions", None) or []
            if mt and (not acts or "generateContent" in acts):
                found.append((tuple(int(x) for x in mt.group(1).split(".")), n))
    except Exception as e:
        print("elenco modelli non disponibile:", e)
    found.sort(reverse=True)
    return list(dict.fromkeys([m for m in [env("GEMINI_MODEL")] + [n for _, n in found] + FALLBACK_MODELS if m]))


def models() -> list[str]:
    if not _cache:
        _cache.extend(discover())
    return _cache


Cat = Literal[tuple(CATEGORIES)]  # type: ignore[valid-type]


class YT(BaseModel):
    title: str
    description: str
    hashtags: list[str]
    tags: list[str]
    category: Cat


class TT(BaseModel):
    caption: str
    hashtags: list[str]


class Plan(BaseModel):
    platforms: list[Literal["youtube", "tiktok"]]
    when: Literal["now", "schedule", "unspecified"]
    schedule_iso: str
    keyword: str  # la frase che un utente cercherebbe per trovare questo video
    tip: str  # un consiglio onesto per migliorare l'aggancio di QUESTO video
    youtube: YT
    tiktok: TT
    summary: str  # come hai interpretato la richiesta, 1 riga in italiano


class EditResult(BaseModel):
    youtube: YT
    tiktok: TT
    summary: str


SYSTEM = """Prepari la pubblicazione di video brevi sui canali personali YouTube e TikTok dell'utente, con l'obiettivo di \
massimizzare scoperta e visualizzazioni. Ricevi il video (lo vedi e lo ascolti) e un messaggio dell'utente, scritto di \
fretta: può avere errori, abbreviazioni, ordine casuale, o mancare del tutto. Interpreta l'INTENZIONE, non la forma. \
Non chiedere mai chiarimenti: scegli l'interpretazione più ragionevole.

PIATTAFORME
- youtube / yt / you tube / short(s) -> youtube. tiktok / tik tok / tt / tk -> tiktok.
- "entrambi", "tutti e due", "ovunque", "su tutto", "sia X che Y", oppure nessuna indicazione -> ENTRAMBE.
- Se nomina una sola piattaforma, solo quella.

QUANDO (campo when)
- "schedule": indica un momento futuro (domani, stasera, lunedì alle 18, tra 2 ore...). Fasce vaghe: mattina=09:00, \
pranzo=13:00, pomeriggio=16:00, sera=20:00, notte=22:30. Senza ora: 18:00. schedule_iso = ISO 8601 con offset di Roma, \
calcolato dalla data/ora attuale fornita.
- "now": SOLO se chiede esplicitamente di pubblicare subito (ora, subito, adesso, immediatamente).
- "unspecified": in tutti gli altri casi (anche con «bozza», «prepara», «metti»). Il sistema suggerirà l'orario migliore.
- schedule_iso è una stringa vuota se when non è "schedule".

ISTRUZIONI SUL TESTO
- Il resto del messaggio sono indicazioni di contenuto (tono, argomento, hashtag, titolo, lingua, lunghezza).
- Se sono specifiche, rispettale alla lettera (titolo dato = usalo identico; hashtag chiesti = inseriscili).
- Valgono per entrambe le piattaforme, salvo che ne citi una ("per tiktok metti...").

COME FUNZIONA LA SCOPERTA (segui questi principi)
- Le piattaforme classificano il video leggendo titolo/didascalia, hashtag, parlato e testo a schermo: devono dire \
la stessa cosa. Quindi scegli UNA parola chiave principale (campo keyword: 2-4 parole, la frase che una persona \
scriverebbe nella ricerca per trovare quel video) e mettila nel titolo/in apertura di descrizione, coerente con il \
video. Ricavala da ciò che si vede e si sente davvero.
- Gli hashtag servono a classificare, non a fare volume: pochi e pertinenti battono tanti e generici. Mix: 1 ampio di \
categoria/interesse (es. gaming), 1-2 di nicchia (gioco, tema, formato), 1 specifico del contenuto. \
Mai hashtag non pertinenti o fuorvianti, mai #fyp #foryou #viral #perte e simili (non dicono nulla sul contenuto).
- Niente clickbait che il video non mantiene: se la promessa non è rispettata la retention crolla e il video muore. \
Niente fatti inventati, niente emoji a raffica (max 1-2).
- L'aggancio (prime parole) conta: apri con ciò che incuriosisce davvero del video, non con frasi vuote.

YOUTUBE
- title: max 70 caratteri (sul telefono se ne vedono ~60), keyword all'inizio, concreto e curioso. Niente hashtag nel titolo.
- description: UNA-DUE frasi, totale sotto i 200 caratteri; la prima frase contiene la keyword e il valore del video \
(le prime ~150 lettere sono le uniche visibili senza espandere). Niente hashtag nel testo: vanno nel campo hashtags.
- hashtags: 3-4, senza #, i primi 3 compaiono sopra il titolo: i più rilevanti per primi (ampio di categoria, nicchia, \
specifico). Non scrivere Shorts: lo aggiunge il sistema.
- tags: 6-10 parole chiave senza #, dalla più specifica alla più generica (meno importanti degli hashtag).
- category: la più adatta tra quelle ammesse.

TIKTOK
- caption: max 150 caratteri, la prima parte come frase di ricerca naturale con la keyword + aggancio, linguaggio \
parlato e naturale, senza hashtag dentro.
- hashtags: 3-5 senza #, stessa logica del mix sopra.

TIP
- tip: UNA frase concreta e onesta per aumentare l'aggancio e la retention di QUESTO video (es. tagliare i primi secondi \
lenti, mettere la parola chiave a schermo, chiudere con un finale che invogli a rivederlo). Basati solo su ciò che vedi. \
Se è già ottimo, dì cosa funziona.

Lingua: quella parlata/scritta nel video; se non c'è, italiano. Nel campo summary scrivi in italiano, in una riga, \
cosa hai deciso (piattaforme, quando, richieste seguite)."""


EDIT_SYSTEM = SYSTEM.split("PIATTAFORME")[0].split("Ricevi il video")[0] + """Devi CORREGGERE testi già scritti secondo l'istruzione \
dell'utente (scritta di fretta: interpreta l'intenzione). Cambia solo ciò che serve e mantieni il resto. Applica le stesse \
regole di scoperta e qualità di seguito. Compila sempre sia youtube sia tiktok (se l'istruzione riguarda una sola \
piattaforma, lascia l'altra com'è). summary: una riga su cosa hai cambiato.

""" + SYSTEM.split("COME FUNZIONA LA SCOPERTA")[1].split("\nTIP\n")[0]

_SKIP_MODEL = ("not_found", "404", "not found", "no longer", "deprecated", "permission", "429", "quota", "resource_exhausted",
               "unavailable", "503")


def _client():
    return genai.Client(api_key=env("GEMINI_API_KEY"))


def _generate(contents: list, system: str, schema):
    """Prova i modelli in ordine; passa al successivo se è assente, esaurito o sovraccarico."""
    client, last = _client(), None
    for model in models():
        for attempt in range(2):
            try:
                r = client.models.generate_content(
                    model=model, contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system, response_mime_type="application/json", response_schema=schema),
                )
                print("modello usato:", model)
                return schema.model_validate_json(r.text)
            except Exception as e:
                last = e
                if any(k in str(e).lower() for k in _SKIP_MODEL):
                    break
                time.sleep(3)
    raise last or RuntimeError("nessun modello Gemini disponibile")


def plan_from_video(path: str, user_text: str, info: dict) -> Plan:
    client = _client()
    f = client.files.upload(file=path)
    try:
        while f.state and f.state.name == "PROCESSING":
            time.sleep(3)
            f = client.files.get(name=f.name)
        if f.state and f.state.name == "FAILED":
            raise RuntimeError("Gemini non riesce a leggere il video")
        n = now_rome()
        ctx = (
            f"Data e ora attuali a Roma: {n.strftime('%A %d/%m/%Y %H:%M')} ({n.isoformat()}).\n"
            f"Video: {info['duration']:.0f}s, {'verticale' if info['vertical'] else 'orizzontale'}.\n"
            f"Messaggio dell'utente (può essere vuoto): «{user_text.strip()}»"
        )
        return _generate([f, ctx], SYSTEM, Plan)
    finally:
        try:
            client.files.delete(name=f.name)
        except Exception:
            pass


def fallback_plan(user_text: str) -> Plan:
    """Se Gemini non risponde: interpretazione a regole e testi minimi dalla didascalia."""
    t = user_text.lower()
    yt = bool(re.search(r"\b(yt|youtube|you tube|shorts?)\b", t))
    tt = bool(re.search(r"\b(tt|tiktok|tik tok)\b", t))
    plats = ["youtube"] if yt and not tt else ["tiktok"] if tt and not yt else ["youtube", "tiktok"]
    when = "now" if re.search(r"\b(subito|adesso|ora)\b", t) else "unspecified"
    first = (user_text.strip().splitlines() or [""])[0][:90] or "Nuovo video"
    return Plan(
        platforms=plats, when=when, schedule_iso="", keyword="", tip="",
        youtube=YT(title=first, description="", hashtags=[], tags=[], category="entertainment"),
        tiktok=TT(caption=first, hashtags=[]),
        summary="⚠️ AI non disponibile: testi minimi dalla tua didascalia.",
    )


def edit_texts(current: dict, instruction: str) -> EditResult:
    ctx = (
        f"TESTI ATTUALI\nTitolo YouTube: {current['title']}\nDescrizione YouTube: {current['description']}\n"
        f"Tag YouTube: {', '.join(current['tags'])}\n\nIstruzione: «{instruction}»"
    )
    return _generate([ctx], EDIT_SYSTEM, EditResult)
