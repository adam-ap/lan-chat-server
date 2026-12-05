/* TERMINAL LAN CHAT v2.0 — browser client (no frameworks, no build step). */
(() => {
  "use strict";

  // ---------- DOM ----------
  const $ = (id) => document.getElementById(id);
  const screen = $("screen"), log = $("log"), input = $("input"), form = $("form");
  const promptEl = $("prompt"), statusEl = $("status"), countEl = $("count");
  const usersEl = $("users"), panel = $("panel"), usersBtn = $("usersBtn");
  const typingEl = $("typing"), shareEl = $("share"), jumpBtn = $("jump");

  // ---------- storage (never trusted to exist) ----------
  const store = {
    get(area, k) { try { return window[area].getItem(k); } catch { return null; } },
    set(area, k, v) { try { v == null ? window[area].removeItem(k) : window[area].setItem(k, v); } catch {} },
  };

  // ---------- state ----------
  const NICK_RE = /^[A-Za-z0-9_\-]{2,16}$/;
  const THEMES = ["green", "amber", "cyan", "white"];
  const MAX_LINES = 1500;
  const BASE_TITLE = "TERMINAL LAN CHAT";

  let mode = "boot";          // boot | nick | key | chat | off
  let info = null;            // /api/info
  let session = null;         // {token, nick, color, host, boot}
  let bootId = null;
  let pendingNick = "";
  let accessKey = store.get("sessionStorage", "tlc.key") || "";
  let es = null;
  let lastId = 0;
  let users = [];
  let lastDm = null;
  let rejoinTimer = null, rejoinDelay = 1000;
  let unread = 0;
  let lastTypingSent = 0;
  const typers = new Map();
  const history = [];
  let histPos = -1;
  const settings = {
    theme: store.get("localStorage", "tlc.theme") || "green",
    beep: store.get("localStorage", "tlc.beep") !== "off",
    mono: store.get("localStorage", "tlc.mono") === "on",
  };
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isNarrow = () => window.matchMedia("(max-width: 720px)").matches;

  // ---------- rendering helpers ----------
  const pad = (n) => String(n).padStart(2, "0");
  const hhmm = (ts) => { const d = new Date(ts); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const sleep = (ms) => new Promise((r) => setTimeout(r, reduceMotion ? 0 : ms));
  const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function nearBottom() {
    return screen.scrollHeight - screen.scrollTop - screen.clientHeight < 80;
  }
  function scrollToEnd() {
    screen.scrollTop = screen.scrollHeight;
    jumpBtn.hidden = true;
  }

  function append(node, forceScroll) {
    const stick = forceScroll || nearBottom();
    log.appendChild(node);
    while (log.childElementCount > MAX_LINES) log.firstElementChild.remove();
    if (stick) scrollToEnd(); else jumpBtn.hidden = false;
  }

  function span(cls, text) {
    const s = document.createElement("span");
    if (cls) s.className = cls;
    s.textContent = text;
    return s;
  }

  // Safe linkify: only http(s) URLs, built with DOM nodes (no innerHTML anywhere).
  function richText(text) {
    const frag = document.createDocumentFragment();
    const parts = text.split(/(https?:\/\/[^\s<>"']+)/g);
    parts.forEach((p, i) => {
      if (i % 2 === 1) {
        const a = document.createElement("a");
        a.href = p; a.textContent = p; a.target = "_blank"; a.rel = "noopener noreferrer";
        frag.appendChild(a);
      } else if (p) {
        frag.appendChild(document.createTextNode(p));
      }
    });
    return frag;
  }

  function print(text, cls = "notice") {
    const p = document.createElement("p");
    p.className = "line " + cls;
    p.textContent = text;
    append(p, true);
    return p;
  }

  function nickSpan(name, color, host) {
    return span("nick c" + (Number(color) % 8), (host ? "@" : "") + name);
  }

  function renderMsg(m) {
    const p = document.createElement("p");
    p.className = "line " + m.type;
    p.appendChild(span("ts", `[${hhmm(m.ts)}] `));
    const me = session && session.nick;

    if (m.type === "chat") {
      p.appendChild(document.createTextNode("<"));
      p.appendChild(nickSpan(m.from, m.color, m.host));
      p.appendChild(document.createTextNode("> "));
      p.appendChild(richText(m.text));
    } else if (m.type === "action") {
      p.appendChild(document.createTextNode("* "));
      p.appendChild(nickSpan(m.from, m.color, m.host));
      p.appendChild(document.createTextNode(" "));
      p.appendChild(richText(m.text));
    } else if (m.type === "dm") {
      const outgoing = m.from === me;
      p.appendChild(document.createTextNode(outgoing ? `[DM -> ${m.to}] ` : `[DM <- ${m.from}] `));
      p.appendChild(richText(m.text));
    } else {
      p.appendChild(document.createTextNode("-!- " + m.text));
    }

    if (me && m.from !== me && (m.type === "chat" || m.type === "action") &&
        new RegExp(`(^|[^A-Za-z0-9_\\-])${escRe(me)}($|[^A-Za-z0-9_\\-])`, "i").test(m.text)) {
      p.classList.add("mention");
    }
    if (m.from === me) p.classList.add("self");
    append(p, m.from === me);
    return p;
  }

  // ---------- UI state ----------
  function setStatus(text, cls) {
    statusEl.textContent = text;
    statusEl.className = "status" + (cls ? " " + cls : "");
  }

  function setPrompt(text) { promptEl.textContent = text; }

  function setMode(m, opts = {}) {
    mode = m;
    input.disabled = m === "boot" || m === "off";
    input.type = m === "key" ? "password" : "text";
    input.value = opts.value || "";
    input.placeholder = opts.placeholder || "";
    input.maxLength = m === "chat" ? (session && session.maxLen) || 1000 : 64;
    input.setAttribute("enterkeyhint", m === "chat" ? "send" : "go");
    if (!input.disabled && !(isNarrow() && m === "chat")) input.focus();
  }

  function applySettings() {
    document.body.classList.remove(...THEMES.map((t) => "theme-" + t));
    document.body.classList.add("theme-" + (THEMES.includes(settings.theme) ? settings.theme : "green"));
    document.body.classList.toggle("mono", settings.mono);
  }

  function updateTitle() {
    document.title = unread ? `(${unread}) ${BASE_TITLE}` : BASE_TITLE;
  }

  function renderShare() {
    shareEl.textContent = "";
    const local = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
    const urls = local && info && info.urls && info.urls.length ? info.urls : [location.origin];
    urls.forEach((u) => { const d = document.createElement("div"); d.textContent = u; shareEl.appendChild(d); });
  }

  function setUsers(list) {
    users = list;
    countEl.textContent = String(list.length);
    usersEl.textContent = "";
    for (const u of list) {
      const li = document.createElement("li");
      li.className = "c" + (u.color % 8) + (session && u.nick === session.nick ? " me" : "");
      li.textContent = (u.host ? "@" : "") + u.nick;
      li.title = u.host ? "host" : "";
      li.addEventListener("click", () => {
        if (mode !== "chat" || (session && u.nick === session.nick)) return;
        input.value = `/msg ${u.nick} `;
        panel.classList.remove("open");
        input.focus();
      });
      usersEl.appendChild(li);
    }
  }

  function renderTyping() {
    const now = Date.now();
    for (const [n, exp] of typers) if (exp < now) typers.delete(n);
    const names = [...typers.keys()];
    typingEl.textContent =
      names.length === 0 ? "" :
      names.length === 1 ? `${names[0]} is typing...` :
      names.length <= 3 ? `${names.join(", ")} are typing...` : "several people are typing...";
  }

  // ---------- alerts ----------
  let audio = null;
  function beep(freq = 880) {
    if (!settings.beep) return;
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const o = audio.createOscillator(), g = audio.createGain();
      o.type = "square"; o.frequency.value = freq; g.gain.value = 0.035;
      o.connect(g); g.connect(audio.destination);
      o.start(); o.stop(audio.currentTime + 0.07);
    } catch {}
  }

  // ---------- network ----------
  async function api(path, body) {
    try {
      const r = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
        cache: "no-store",
      });
      let data = {};
      try { data = await r.json(); } catch {}
      return { ok: r.ok, status: r.status, data };
    } catch {
      return { ok: false, status: 0, data: { error: "HOST UNREACHABLE" } };
    }
  }

  async function fetchInfo() {
    try {
      const r = await fetch("/api/info", { cache: "no-store" });
      if (!r.ok) throw new Error();
      return await r.json();
    } catch { return null; }
  }

  function closeStream() {
    if (es) { es.onerror = null; es.close(); es = null; }
  }

  function connect() {
    closeStream();
    setStatus("CONNECTING", "warn");
    const src = new EventSource(`/api/stream?token=${encodeURIComponent(session.token)}&since=${lastId}`);
    es = src;
    src.onopen = () => { setStatus("ONLINE", "online"); rejoinDelay = 1000; };
    src.addEventListener("msg", (e) => onMsg(JSON.parse(e.data)));
    src.addEventListener("users", (e) => setUsers(JSON.parse(e.data)));
    src.addEventListener("typing", (e) => {
      typers.set(JSON.parse(e.data).nick, Date.now() + 4000);
      renderTyping();
    });
    src.addEventListener("kicked", (e) => {
      const reason = JSON.parse(e.data).reason;
      const nick = session ? session.nick : pendingNick;
      closeStream();
      endSession();
      print(`!! CONNECTION TERMINATED BY HOST${reason ? " (" + reason + ")" : ""}`, "error");
      print("Enter a handle to reconnect.");
      askNick(nick);
    });
    src.onerror = () => {
      if (es !== src) return;
      setStatus("RECONNECTING", "warn");
      // CLOSED means the server refused the stream (session gone, e.g. server restarted).
      if (src.readyState === EventSource.CLOSED) { closeStream(); scheduleRejoin(); }
    };
  }

  function onMsg(m) {
    if (m.id <= lastId) return;
    lastId = m.id;
    const p = renderMsg(m);
    if (m.from) { typers.delete(m.from); renderTyping(); }
    const mine = session && m.from === session.nick;
    if (m.type === "dm" && !mine) {
      lastDm = m.from;
      beep(660);
      try { navigator.vibrate && navigator.vibrate(60); } catch {}
    } else if (p.classList.contains("mention")) {
      beep(880);
    }
    if (document.hidden && !mine && m.type !== "system") { unread++; updateTitle(); }
  }

  function scheduleRejoin() {
    if (mode !== "chat" || rejoinTimer) return;
    rejoinTimer = setTimeout(() => { rejoinTimer = null; rejoin(); }, rejoinDelay);
    rejoinDelay = Math.min(rejoinDelay * 2, 10000);
  }

  async function rejoin() {
    if (mode !== "chat" || !session) return false;
    const r = await api("/api/join", { token: session.token, nick: session.nick, key: accessKey });
    if (r.ok) { startSession(r.data, true); return true; }
    if (r.status === 0 || r.status >= 500 || r.status === 429) { scheduleRejoin(); return false; }
    // The handle was taken or the key changed: fall back to the login prompt.
    const nick = session.nick;
    closeStream();
    endSession();
    print("!! " + (r.data.error || "RECONNECT FAILED"), "error");
    if (r.status === 403) { pendingNick = nick; askKey(); } else askNick(nick);
    return false;
  }

  // ---------- session lifecycle ----------
  function startSession(s, silent) {
    if (bootId && s.boot !== bootId) {
      lastId = 0;
      print("-- host server was restarted; earlier messages are gone");
    }
    bootId = s.boot;
    session = s;
    store.set("sessionStorage", "tlc.token", s.token);
    store.set("localStorage", "tlc.nick", s.nick);
    setPrompt(`${s.nick}@lan:~$`);
    setMode("chat", { placeholder: "type a message, or /help" });
    connect();
    if (!silent) {
      print(`-- link established as ${s.host ? "@" : ""}${s.nick}${s.host ? " (host)" : ""}. Type /help for commands.`);
    }
  }

  function endSession() {
    session = null;
    store.set("sessionStorage", "tlc.token", null);
    clearTimeout(rejoinTimer); rejoinTimer = null;
    setUsers([]);
    typers.clear(); renderTyping();
    setStatus("OFFLINE");
  }

  function askNick(prefill) {
    setPrompt("HANDLE>");
    setMode("nick", { value: prefill || "", placeholder: "pick a handle" });
  }

  function askKey() {
    setPrompt("ACCESS KEY>");
    setMode("key", { placeholder: "ask the host for the key" });
  }

  async function doJoin(extra = {}) {
    setMode("off");
    print(`> connecting as ${pendingNick} ...`);
    const r = await api("/api/join", { nick: pendingNick, key: accessKey, ...extra });
    if (r.ok) {
      store.set("sessionStorage", "tlc.key", accessKey || null);
      return startSession(r.data);
    }
    print("!! " + (r.data.error || "JOIN FAILED"), "error");
    if (r.status === 403 || r.status === 429) { accessKey = ""; askKey(); }
    else askNick(pendingNick);
  }

  // ---------- commands ----------
  const HELP = [
    "COMMANDS",
    "  /help                  show this list",
    "  /nick <handle>         change your handle",
    "  /me <action>           describe an action",
    "  /msg <handle> <text>   private message (alias /w)",
    "  /r <text>              reply to the last private message",
    "  /who                   list who is online",
    "  /clear                 clear your screen",
    "  /theme <name>          green | amber | cyan | white",
    "  /mono                  toggle coloured handles",
    "  /beep                  toggle sound alerts",
    "  /quit                  disconnect",
    "  /kick <handle> [why]   remove a user (host only)",
    "KEYS: Up/Down = previous lines, Tab = complete a handle, // = send a literal slash",
  ];

  function localCommand(text) {
    const [raw, ...rest] = text.split(" ");
    const cmd = raw.slice(1).toLowerCase();
    const arg = rest.join(" ").trim();
    switch (cmd) {
      case "help": case "?":
        HELP.forEach((l) => print(l)); return true;
      case "clear": case "cls":
        log.textContent = ""; return true;
      case "who": case "users": case "list":
        print(`-- ${users.length} online: ` + users.map((u) => (u.host ? "@" : "") + u.nick).join(", "));
        return true;
      case "theme":
        if (!THEMES.includes(arg.toLowerCase())) { print(`-- themes: ${THEMES.join(", ")} (current: ${settings.theme})`); return true; }
        settings.theme = arg.toLowerCase(); store.set("localStorage", "tlc.theme", settings.theme);
        applySettings(); print(`-- theme set to ${settings.theme}`); return true;
      case "mono":
        settings.mono = !settings.mono; store.set("localStorage", "tlc.mono", settings.mono ? "on" : "off");
        applySettings(); print(`-- coloured handles ${settings.mono ? "off" : "on"}`); return true;
      case "beep":
        settings.beep = !settings.beep; store.set("localStorage", "tlc.beep", settings.beep ? "on" : "off");
        print(`-- sound alerts ${settings.beep ? "on" : "off"}`); if (settings.beep) beep(); return true;
      case "quit": case "exit": case "logout":
        quit(); return true;
      case "r": case "reply":
        if (!lastDm) { print("!! nobody has messaged you privately yet", "error"); return true; }
        if (!arg) { print("!! usage: /r <text>", "error"); return true; }
        send(`/msg ${lastDm} ${arg}`); return true;
    }
    return false;
  }

  async function quit() {
    const token = session && session.token;
    const nick = session && session.nick;
    closeStream();
    endSession();
    if (token) await api("/api/leave", { token });
    print("-- session closed. Enter a handle to reconnect.");
    askNick(nick);
  }

  async function send(text, retried) {
    if (!session) return;
    const r = await api("/api/send", { token: session.token, text });
    if (r.ok) {
      if (r.data.nick && session) {
        session.nick = r.data.nick;
        store.set("localStorage", "tlc.nick", r.data.nick);
        setPrompt(`${r.data.nick}@lan:~$`);
      }
      return;
    }
    if (r.status === 401 && !retried) {
      print("-- session expired, reconnecting...");
      if (await rejoin()) return send(text, true);
      return;
    }
    print("!! " + (r.data.error || "SEND FAILED"), "error");
    if (r.status === 0) input.value = input.value || text; // give the text back so it is not lost
  }

  // ---------- input handling ----------
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const value = input.value;
    const text = value.trim();

    if (mode === "nick") {
      if (!NICK_RE.test(text)) { print("!! handle must be 2-16 chars: letters, digits, _ or -", "error"); return; }
      pendingNick = text;
      if (info && info.keyRequired && !accessKey) return askKey();
      return doJoin();
    }
    if (mode === "key") {
      if (!text) return;
      accessKey = text;
      input.value = "";
      return doJoin();
    }
    if (mode !== "chat" || !text) return;

    input.value = "";
    history.push(value); if (history.length > 100) history.shift();
    histPos = -1;
    if (text.startsWith("/") && !text.startsWith("//") && localCommand(text)) return;
    send(text);
  });

  input.addEventListener("keydown", (e) => {
    if (mode !== "chat") return;
    if (e.key === "ArrowUp" && history.length) {
      e.preventDefault();
      histPos = histPos < 0 ? history.length - 1 : Math.max(0, histPos - 1);
      input.value = history[histPos];
    } else if (e.key === "ArrowDown" && histPos >= 0) {
      e.preventDefault();
      histPos++;
      if (histPos >= history.length) { histPos = -1; input.value = ""; } else input.value = history[histPos];
    } else if (e.key === "Tab") {
      const m = input.value.slice(0, input.selectionStart).match(/(\S+)$/);
      if (!m) return;
      const word = m[1].toLowerCase();
      const hit = users.map((u) => u.nick).find((n) => n.toLowerCase().startsWith(word) && (!session || n !== session.nick));
      if (!hit) return;
      e.preventDefault();
      const before = input.value.slice(0, input.selectionStart - m[1].length);
      const after = input.value.slice(input.selectionStart);
      const suffix = before.trim() === "" ? ": " : " ";
      input.value = before + hit + suffix + after;
      const pos = (before + hit + suffix).length;
      input.setSelectionRange(pos, pos);
    } else if (e.key === "Escape") {
      panel.classList.remove("open");
    }
  });

  input.addEventListener("input", () => {
    if (mode !== "chat" || !session || !input.value || input.value.startsWith("/")) return;
    const now = Date.now();
    if (now - lastTypingSent > 2500) {
      lastTypingSent = now;
      api("/api/typing", { token: session.token });
    }
  });

  usersBtn.addEventListener("click", () => {
    if (isNarrow()) panel.classList.toggle("open");
    else panel.classList.toggle("closed");
  });
  screen.addEventListener("click", () => panel.classList.remove("open"));
  screen.addEventListener("scroll", () => { if (nearBottom()) jumpBtn.hidden = true; });
  jumpBtn.addEventListener("click", scrollToEnd);

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      unread = 0; updateTitle();
      // Phones often drop connections in the background; reconnect straight away.
      if (mode === "chat" && session && (!es || es.readyState === EventSource.CLOSED)) {
        clearTimeout(rejoinTimer); rejoinTimer = null; rejoinDelay = 1000; rejoin();
      }
    }
  });
  window.addEventListener("resize", () => { if (nearBottom()) scrollToEnd(); });

  setInterval(renderTyping, 1000);

  // ---------- boot ----------
  const LOGO = String.raw` _____  ___  ___  __  __
|_   _|| __|| _ \|  \/  |
  | |  | _| |   /| |\/| |
  |_|  |___||_|_\|_|  |_|`;

  async function boot() {
    applySettings();
    const logo = document.createElement("pre");
    logo.className = "logo";
    logo.textContent = LOGO;
    append(logo, true);
    print("LAN CHAT v2.0 :: local network relay", "notice");
    print("no cloud. no accounts. no installs.", "notice");
    print("");
    await sleep(250);
    print("> init terminal ........ OK");
    await sleep(150);
    const line = print("> contacting host ...... ");
    while (!(info = await fetchInfo())) {
      line.textContent = "> contacting host ...... FAIL (retrying)";
      setStatus("HOST UNREACHABLE", "warn");
      await new Promise((r) => setTimeout(r, 3000));
    }
    line.textContent = `> contacting host ...... OK  ${location.host}`;
    await sleep(150);
    print(`> link ................. LOCAL NETWORK`);
    await sleep(120);
    print(`> users online ......... ${info.online}`);
    if (info.keyRequired) { await sleep(120); print("> access key ........... REQUIRED"); }
    bootId = info.boot;
    renderShare();
    setStatus("STANDBY");
    print("");

    // Resume this tab's session after a reload, if it is still alive.
    const token = store.get("sessionStorage", "tlc.token");
    const savedNick = store.get("localStorage", "tlc.nick") || "";
    if (token && savedNick) {
      pendingNick = savedNick;
      return doJoin({ token });
    }
    print("Enter a handle (2-16 chars: letters, digits, _ -) and press ENTER.");
    askNick(savedNick);
  }

  boot();
})();
