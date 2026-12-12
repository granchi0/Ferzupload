"""Da eseguire UNA volta (opzionale, solo per le bozze TikTok via API).
1) python tools/tiktok_token.py url      -> stampa l'indirizzo da aprire nel browser (autorizza con il tuo account)
2) TikTok ti rimanda sulla pagina /tiktok/callback del Worker che mostra il codice
3) python tools/tiktok_token.py CODICE   -> scambia il codice e salva il refresh token nel Worker
Variabili: TT_CLIENT_KEY, TT_CLIENT_SECRET, WORKER_URL, INTERNAL_SECRET"""
import os
import sys
import urllib.parse

import requests

key, secret = os.environ["TT_CLIENT_KEY"], os.environ["TT_CLIENT_SECRET"]
worker = os.environ["WORKER_URL"].rstrip("/")
redirect = f"{worker}/tiktok/callback"

if sys.argv[1] == "url":
    q = urllib.parse.urlencode({"client_key": key, "scope": "user.info.basic,video.upload", "response_type": "code",
                                "redirect_uri": redirect, "state": "social-bot"})
    print("Apri:\nhttps://www.tiktok.com/v2/auth/authorize/?" + q)
else:
    r = requests.post("https://open.tiktokapis.com/v2/oauth/token/", data={
        "client_key": key, "client_secret": secret, "code": urllib.parse.unquote(sys.argv[1]),
        "grant_type": "authorization_code", "redirect_uri": redirect,
    }).json()
    if "refresh_token" not in r:
        sys.exit(f"Errore: {r}")
    requests.put(f"{worker}/internal/state/tt_refresh", data=r["refresh_token"],
                 headers={"X-Internal-Secret": os.environ["INTERNAL_SECRET"]}).raise_for_status()
    print("Fatto: refresh token salvato nel Worker (si rinnova da solo).")
