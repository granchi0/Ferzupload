# Social bot — Telegram → YouTube + TikTok

Mandi un video al bot con una didascalia libera. Gemini lo guarda, capisce cosa vuoi e scrive titolo, descrizione e hashtag ottimizzati per la scoperta.

Nessun terminale, nessuna installazione: solo browser. Tempo: ~30 minuti, la metà per Google Cloud.

> **Repository pubblico:** nei file non c'è nessun dato personale né chiave. Tutto ciò che è privato sta nei *Secrets* di GitHub e di Cloudflare. Non incollare mai chiavi dentro ai file. I log delle esecuzioni (tab Actions) sono pubblici: il bot ci scrive pochissimo e GitHub nasconde i secret, ma non fare screenshot dei messaggi di errore senza guardarli.

## 1. GitHub
1. Crea un repository **pubblico** (es. `social-bot`).
2. Add file → **Upload files** → trascina dentro tutto il contenuto di questa cartella. Controlla che esista la cartella `.github/workflows/` (se non c'è, perché il tuo sistema nasconde le cartelle col punto: Add file → Create new file → nome `.github/workflows/process.yml` → incolla il contenuto del file omonimo).
3. Crea il token per il server Cloudflare: github.com/settings/personal-access-tokens/new → *Repository access*: Only select repositories → il tuo repo → *Permissions → Contents: Read and write* → Generate. Copia il token (`github_pat_…`): è il **GITHUB_TOKEN** del punto 5. Se imposti una scadenza, ricordati di rinnovarlo: alla scadenza il bot ti scrive «❌ Non riesco ad avviare l'elaborazione».

## 2. Telegram
@BotFather → `/newbot` → copia il **token**. Poi invia un messaggio qualsiasi al tuo nuovo bot (serve dopo).

## 3. Gemini
aistudio.google.com/apikey → *Create API key* → copia la chiave (**GEMINI_API_KEY**). Il modello lo sceglie il bot da solo (il Flash stabile più recente disponibile).

## 4. YouTube (il passo più lungo)
1. console.cloud.google.com/projectcreate → crea un progetto.
2. console.cloud.google.com/apis/library/youtube.googleapis.com → **Abilita**.
3. console.cloud.google.com/auth/overview → *Inizia*: nome app, tua email, pubblico **Esterno**, accetta.
4. console.cloud.google.com/auth/audience → **Pubblica app** («In produzione»). Se resta in «Test» il collegamento scade dopo 7 giorni.
5. console.cloud.google.com/auth/clients → *Crea client* → tipo **Applicazione web** → *URI di reindirizzamento autorizzati*: `https://developers.google.com/oauthplayground` → Crea → copia **ID client** e **Segreto client**.
6. developers.google.com/oauthplayground → ingranaggio ⚙ in alto a destra → spunta *Use your own OAuth credentials* → incolla ID e segreto.
7. A sinistra, in fondo, nella casella «Input your own scopes» scrivi `https://www.googleapis.com/auth/youtube` → **Authorize APIs** → scegli l'account del canale → se compare «App non verificata» (è la tua): *Avanzate → Vai a… (non sicura)* → Consenti.
8. **Exchange authorization code for tokens** → copia il **Refresh token**.

Hai ora: `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.

## 5. Cloudflare (il centralino, gratis)
1. dash.cloudflare.com → crea l'account gratuito.
2. *Storage & databases → KV → Create* → nome `STATE`.
3. *Workers & Pages → Create → Hello World* → nome `social-bot` → Deploy → **Edit code** → cancella tutto, incolla il contenuto di `worker/src/index.js` → **Deploy**. Annota l'indirizzo `https://social-bot.XXXX.workers.dev`.
4. Nel Worker: *Settings → Bindings → Add → KV namespace* → variabile `STATE` → seleziona il namespace.
5. *Settings → Trigger events → Add → Cron* → `*/5 * * * *`.
6. *Settings → Variables and Secrets* → aggiungi come **Secret**:

| Nome | Valore |
|---|---|
| `TELEGRAM_TOKEN` | token di BotFather |
| `WEBHOOK_SECRET` | una stringa casuale lunga (lettere e numeri) |
| `INTERNAL_SECRET` | un'altra stringa casuale lunga |
| `GITHUB_TOKEN` | il token del punto 1.3 |
| `GITHUB_REPO` | `tuoutente/social-bot` |
| `ALLOWED_CHAT_ID` | per ora `0` (lo cambi al punto 7) |

## 6. Collega Telegram al server
Incolla nel browser (sostituendo le tre parti) e premi Invio; deve rispondere `"ok":true`:

```
https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://social-bot.XXXX.workers.dev/webhook&secret_token=<WEBHOOK_SECRET>&drop_pending_updates=true
```

## 7. Il tuo chat id
Scrivi `/id` al bot: ti risponde con il numero. Torna su Cloudflare → Settings → Variables and Secrets → modifica `ALLOWED_CHAT_ID` con quel numero → Deploy. Da ora il bot risponde solo a te.

## 8. Chiavi su GitHub
Repo → *Settings → Secrets and variables → Actions → New repository secret* (7 secret):

`TELEGRAM_TOKEN` · `GEMINI_API_KEY` · `YT_CLIENT_ID` · `YT_CLIENT_SECRET` · `YT_REFRESH_TOKEN` · `WORKER_URL` (l'indirizzo workers.dev, senza `/` finale) · `INTERNAL_SECRET` (identico a quello di Cloudflare)

## Prova
Scrivi `/stato` al bot: dopo ~30 secondi ti dice cosa funziona (✅) e cosa no (❌, con cosa correggere). Poi mandagli un video.

---

## Come si usa
Manda un video con una didascalia a piacere (anche sbagliata): `yt` · `solo tiktok` · `tutti e due domani sera` · `tt lunedì 18 tono ironico` · `titolo: Che fortuna! hashtag gaming`. Senza didascalia: entrambe le piattaforme, tutto automatico.

- **YouTube:** caricato come privato con tutto compilato; lo rendi pubblico da Studio.
- **TikTok:** didascalia pronta da copiare.
- **Orario:** se non lo scrivi, il bot consiglia YouTube 18:00 e TikTok 20:00 e imposta i promemoria. Scrivi «ora» per pubblicare subito.
- **Correzioni:** rispondi al messaggio YouTube (quello con `yt:…`) dicendo cosa cambiare.
- **/stato:** controlla Gemini, YouTube, TikTok e il server.
- Ogni video riceve un esito ✅ / ⚠️ / ❌, la parola chiave scelta e un consiglio per migliorare l'aggancio.

## Facoltativo
- **Variabili repo** (Settings → Variables): `YT_PRIVACY=public` o `unlisted` (dopo un eventuale audit YouTube il bot pubblica da solo); `GEMINI_MODEL` per forzare un modello.
- **Bozze TikTok via API:** richiede un'app TikTok abilitata e Python: `pip install requests`, poi `python tools/tiktok_token.py url` e `python tools/tiktok_token.py CODICE` (variabili `TT_CLIENT_KEY`, `TT_CLIENT_SECRET`, `WORKER_URL`, `INTERNAL_SECRET`) e i secret GitHub `TT_CLIENT_KEY`/`TT_CLIENT_SECRET`. Se TikTok non abilita l'app, il bot continua a mandarti la didascalia da copiare.
- **Video oltre 20 MB:** secret GitHub `TG_API_ID` e `TG_API_HASH` (my.telegram.org). Percorso non testato.

## Limiti
- Gli upload YouTube di un progetto non verificato restano privati: l'ultimo tap in Studio è tuo. Quota: ~6 upload al giorno.
- Gli orari consigliati sintetizzano studi pubblici che non concordano del tutto: dopo qualche settimana confrontali con le tue statistiche e cambia `SLOTS` in `bot/main.py`.
