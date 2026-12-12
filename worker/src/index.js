// Cloudflare Worker: webhook Telegram -> GitHub Action, promemoria programmati, stato (token TikTok).
// Secrets: TELEGRAM_TOKEN, WEBHOOK_SECRET, GITHUB_TOKEN, INTERNAL_SECRET
// Vars:    ALLOWED_CHAT_ID, GITHUB_REPO ("utente/repo")
// KV:      STATE

const TG = (env, method) => `https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/${method}`;
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const STATE_KEYS = new Set(["tt_refresh"]);

async function tg(env, method, body) {
  const r = await fetch(TG(env, method), {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  return r.json();
}

const say = (env, chat_id, text, reply_to) =>
  tg(env, "sendMessage", {
    chat_id,
    text,
    parse_mode: "HTML",
    ...(reply_to ? { reply_parameters: { message_id: reply_to, allow_sending_without_reply: true } } : {}),
  });

async function dispatch(env, event_type, client_payload) {
  const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "social-bot-worker",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ event_type, client_payload }),
  });
  if (!r.ok) throw new Error(`GitHub ${r.status}: ${(await r.text()).slice(0, 200)}`);
}

const HELP =
  "👋 <b>Mandami un video</b> con una didascalia libera, anche scritta male.\n\n" +
  "Esempi:\n" +
  "• <code>yt</code> → solo YouTube\n" +
  "• <code>tiktok domani alle 18</code>\n" +
  "• <code>tutti e due, tono ironico, parla del boss finale</code>\n" +
  "• <code>titolo: Che fortuna! hashtag gaming</code>\n\n" +
  "Senza didascalia: entrambe le piattaforme, tutto automatico.\n" +
  "Per correggere un testo: <b>rispondi</b> al messaggio con il codice <code>yt:…</code> scrivendo cosa cambiare (es. «titolo più corto»).\n" +
  "Se qualcosa non va: <b>/stato</b> controlla Gemini, YouTube, TikTok e il collegamento col server.";

async function handleUpdate(update, env) {
  const msg = update.message;
  if (!msg) return;
  // /id: svela il tuo chat id (serve solo in fase di installazione, non permette nulla a nessuno)
  if ((msg.text || "").startsWith("/id"))
    return void (await say(env, msg.chat.id, `Il tuo chat id è <code>${msg.chat.id}</code>`, msg.message_id));
  if (String(msg.chat.id) !== String(env.ALLOWED_CHAT_ID)) return; // solo tu

  const chat_id = msg.chat.id;
  const media =
    msg.video ||
    (msg.document && String(msg.document.mime_type || "").startsWith("video/") ? msg.document : null) ||
    msg.animation;

  try {
    if (media) {
      // anti-doppioni: lo stesso video inviato due volte in pochi minuti viene elaborato una volta sola
      const seen = `seen:${media.file_unique_id || media.file_id}`;
      if (await env.STATE.get(seen)) return void (await say(env, chat_id, "⏳ Questo video è già in elaborazione.", msg.message_id));
      await env.STATE.put(seen, "1", { expirationTtl: 300 });

      // più video inviati insieme: la didascalia è solo sul primo, gli altri la ereditano
      let caption = msg.caption || "";
      if (msg.media_group_id) {
        const k = `mg:${msg.media_group_id}`;
        if (caption) await env.STATE.put(k, caption, { expirationTtl: 120 });
        else {
          await new Promise((r) => setTimeout(r, 2500));
          caption = (await env.STATE.get(k)) || "";
        }
      }

      await dispatch(env, "video", {
        chat_id,
        message_id: msg.message_id,
        file_id: media.file_id,
        file_name: media.file_name || "",
        file_size: media.file_size || 0,
        caption,
      });
      await say(env, chat_id, "📥 Ricevuto, ci lavoro (circa 1 minuto)…", msg.message_id);
      return;
    }

    const text = msg.text || "";
    if (text.startsWith("/start") || text.startsWith("/help")) return void (await say(env, chat_id, HELP));
    if (text.startsWith("/stato") || text.startsWith("/test")) {
      await dispatch(env, "check", { chat_id, message_id: msg.message_id });
      return void (await say(env, chat_id, "🔍 Controllo che tutto funzioni (circa 30 secondi)…", msg.message_id));
    }

    const replied = msg.reply_to_message?.text || "";
    const m = replied.match(/yt:([A-Za-z0-9_-]{11})/);
    if (text && m) {
      await dispatch(env, "edit", { chat_id, message_id: msg.message_id, video_id: m[1], instruction: text });
      await say(env, chat_id, "✏️ Modifico…", msg.message_id);
      return;
    }

    await say(env, chat_id, "Mandami un video (con o senza didascalia). /help per gli esempi.", msg.message_id);
  } catch (e) {
    await say(env, chat_id, `❌ Non riesco ad avviare l'elaborazione: ${esc(e.message)}`, msg.message_id);
  }
}

async function internal(req, env, url) {
  if (req.headers.get("X-Internal-Secret") !== env.INTERNAL_SECRET) return new Response("forbidden", { status: 403 });

  if (url.pathname === "/internal/schedule" && req.method === "POST") {
    const b = await req.json(); // {chat_id, file_id, due_ms, note, tiktok, yt_link}
    const due = Number(b.due_ms);
    if (!due || !b.chat_id) return new Response("bad request", { status: 400 });
    const key = `rem:${String(due).padStart(14, "0")}:${crypto.randomUUID().slice(0, 8)}`;
    await env.STATE.put(key, JSON.stringify(b), { expirationTtl: 60 * 60 * 24 * 90 });
    return new Response("ok");
  }

  const m = url.pathname.match(/^\/internal\/state\/(\w+)$/);
  if (m && STATE_KEYS.has(m[1])) {
    if (req.method === "GET") return new Response((await env.STATE.get(m[1])) ?? "", { status: 200 });
    if (req.method === "PUT") {
      await env.STATE.put(m[1], await req.text());
      return new Response("ok");
    }
  }
  return new Response("not found", { status: 404 });
}

async function sendDue(env, now = Date.now()) {
  const list = await env.STATE.list({ prefix: "rem:" });
  for (const { name } of list.keys) {
    const due = Number(name.split(":")[1]);
    if (due > now) break; // chiavi ordinate: le successive sono nel futuro
    const raw = await env.STATE.get(name);
    await env.STATE.delete(name);
    if (!raw) continue;
    const r = JSON.parse(raw);
    try {
      if (r.file_id) await tg(env, "sendVideo", { chat_id: r.chat_id, video: r.file_id, caption: "⏰ È ora di pubblicare!" });
      let text = "⏰ <b>Promemoria pubblicazione</b>";
      if (r.note) text += `\n${esc(r.note)}`;
      if (r.yt_link) text += `\n\n▶️ YouTube (rendilo pubblico):\n${esc(r.yt_link)}`;
      if (r.tiktok) text += `\n\n🎵 TikTok (tocca per copiare):\n<code>${esc(r.tiktok)}</code>`;
      await say(env, r.chat_id, text);
    } catch (e) {
      await say(env, r.chat_id, `⚠️ Promemoria non inviato correttamente: ${esc(e.message)}`);
    }
  }
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);

    if (url.pathname === "/webhook" && req.method === "POST") {
      if (req.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET)
        return new Response("forbidden", { status: 403 });
      const update = await req.json();
      ctx.waitUntil(handleUpdate(update, env));
      return new Response("ok");
    }

    // redirect OAuth di TikTok: mostra il codice da incollare nello script tools/tiktok_token.py
    if (url.pathname === "/tiktok/callback") {
      const code = url.searchParams.get("code") || "";
      return new Response(
        `<!doctype html><meta charset=utf-8><body style="font-family:sans-serif;padding:2rem">` +
          `<h3>Codice TikTok</h3><p>Copialo e incollalo nello script:</p><pre style="word-break:break-all">${esc(code)}</pre>`,
        { headers: { "content-type": "text/html; charset=utf-8" } },
      );
    }

    if (url.pathname.startsWith("/internal/")) return internal(req, env, url);
    return new Response("ok");
  },

  async scheduled(_event, env, ctx) {
    ctx.waitUntil(sendDue(env));
  },
};
