#!/usr/bin/env node
/**
 * mcp-macos-popup — daemon
 *
 * Persistent Electron process that listens on a local HTTP port and turns
 * JSON payloads into beautiful macOS popup notifications.
 *
 * Endpoints (127.0.0.1 only):
 *   GET  /health          -> {"ok":true}
 *   GET  /screens         -> list every display + the focused one
 *   GET  /focused_screen  -> the display that currently has focus
 *   POST /popup           -> create a popup {mode,title,message,markdown,level,duration,source,screen,buttons,answer_file}
 *                            buttons: [{label,url|copy|trigger|action+value,style}] or "Label | url | style"
 *                            fenced ```buttons blocks in markdown render the same thing.
 *                            url/target may be an elia-subworker-trigger: href; trigger is
 *                            {agent,prompt,url?} and posts to EliaTopBar :5790 (Devin/opencode
 *                            routing) with the Bun bridge :5656 as fallback.
 *                            answer_file: absolute JSON path; receives the clicked button,
 *                            or reason "dismissed"/"timeout"/"closed", written once and
 *                            atomically so an agent can wait on the file.
 *   POST /dismiss_all     -> close every open popup (writes a "dismissed" answer first)
 */

const { app, BrowserWindow, screen, nativeTheme, shell, clipboard, ipcMain } = require("electron");
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { normalizeAnswerFile, clearAnswerFile, writeAnswerFile } = require("./answers.js");

const PORT = parseInt(process.env.POPUP_PORT || "5789", 10);
const MARGIN = 16;
const GAP = 12;
const WIDTHS = { notify: 380, docs: 480 };
const LEVELS = new Set(["info", "success", "warning", "error"]);

/** @type {Map<number, {win: BrowserWindow, height: number, id: number}[]>} */
const stacks = new Map();
let nextId = 1;

// ─── Screen helpers ─────────────────────────────────────────────────────────

function displayInfo(d, focusedId) {
  const b = d.bounds || {};
  const w = d.workArea || b;
  return {
    id: d.id,
    label: d.label || `Display ${d.id}`,
    primary: d.id === screen.getPrimaryDisplay().id,
    focused: d.id === focusedId,
    bounds: { x: b.x, y: b.y, width: b.width, height: b.height },
    workArea: { x: w.x, y: w.y, width: w.width, height: w.height },
    scaleFactor: d.scaleFactor,
    internal: !!d.internal,
  };
}

function focusedDisplay() {
  const focusedWindow = BrowserWindow.getFocusedWindow();
  if (focusedWindow && !focusedWindow.isDestroyed()) {
    return screen.getDisplayNearestPoint(focusedWindow.getBounds());
  }
  return screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
}

function allDisplays() {
  const focused = focusedDisplay();
  return screen.getAllDisplays().map((d) => displayInfo(d, focused ? focused.id : null));
}

function resolveDisplay(spec) {
  const displays = screen.getAllDisplays();
  const primary = screen.getPrimaryDisplay();
  if (spec == null || spec === "" || spec === "primary") return primary;
  if (spec === "focused" || spec === "focus") return focusedDisplay() || primary;
  const wanted = String(spec).trim().toLowerCase();
  if (wanted === "primary") return primary;
  const byId = displays.find((d) => String(d.id) === wanted);
  if (byId) return byId;
  const byLabel = displays.find((d) => (d.label || "").toLowerCase() === wanted);
  if (byLabel) return byLabel;
  const index = Number(spec);
  if (!Number.isNaN(index) && displays[index]) return displays[index];
  return primary;
}

function getStack(displayId) {
  if (!stacks.has(displayId)) stacks.set(displayId, []);
  return stacks.get(displayId);
}

function removeFromStack(item) {
  for (const stack of stacks.values()) {
    const idx = stack.findIndex((i) => i === item);
    if (idx !== -1) {
      stack.splice(idx, 1);
      repositionStack(item.displayId);
      return;
    }
  }
}

// A tall docs card can eat the whole right edge. When the next card no longer
// fits below it, it opens a second column to the left instead of landing half
// off the bottom of the screen. Two columns max — a third would leave the
// display, and the card would be invisible with `ok: true` anyway.
const MAX_COLUMNS = 2;
const COL_STRIDE = WIDTHS.docs + GAP;

function repositionStack(displayId) {
  const stack = stacks.get(displayId);
  if (!stack) return;
  const display = screen.getAllDisplays().find((d) => d.id === displayId) || screen.getPrimaryDisplay();
  const area = display.workArea;
  const bottom = area.y + area.height - MARGIN;
  let col = 0;
  let y = area.y + MARGIN;
  // Pack from scratch, oldest first: the right column fills top to bottom, the
  // overflow opens a column on the left. When a card closes, everything is
  // re-packed, so the left column slides back into the place the right one
  // freed instead of leaving a hole.
  for (const item of stack) {
    if (item.win.isDestroyed()) continue;
    const [w] = item.win.getSize();
    if (y + item.height > bottom && col < MAX_COLUMNS - 1) {
      col += 1;
      y = area.y + MARGIN;
    }
    item.col = col;
    item.win.setPosition(area.x + area.width - w - MARGIN - col * COL_STRIDE, y);
    y += item.height + GAP;
  }
}

function closePopup(item) {
  if (item.win.isDestroyed()) return;
  item.win.webContents.send("fade-out");
  setTimeout(() => {
    if (!item.win.isDestroyed()) item.win.close();
  }, 260);
}

// ─── Answer files ───────────────────────────────────────────────────────────
//
// A card created with `answer_file` leaves exactly one JSON object on disk the
// first time it is resolved: a button click (reason "button"), a dismissal
// ("dismissed"), the duration running out ("timeout"), or the window closing by
// another path ("closed"). Later events are ignored — one card, one answer.
//
// Write happens before the action runs (browser open, clipboard, trigger) so a
// crash or a slow trigger can never swallow the answer.

function answerPayload(item, reason, button) {
  return {
    version: 1,
    id: item.id,
    title: item.title,
    mode: item.mode,
    source: item.source,
    screen: item.displayId,
    reason,
    answered_at: new Date().toISOString(),
    button: button || null,
    answer_file: item.answerFile,
  };
}

function writeAnswer(item, reason, button) {
  if (!item.answerFile || item.answered) return false;
  try {
    writeAnswerFile(item.answerFile, answerPayload(item, reason, button));
    item.answered = true;
    console.log(`[daemon] answer #${item.id} ${reason} -> ${item.answerFile}`);
    return true;
  } catch (err) {
    console.error("[daemon] answer write failed:", err && err.message ? err.message : err);
    return false;
  }
}

function buttonAnswer(act) {
  const action = String(act.action || "dismiss");
  const value = act.value == null ? "" : String(act.value);
  const trigger = action === "trigger"
    ? normalizeTrigger(act.trigger) || parseTriggerHref(value)
    : null;
  return {
    index: Number.isInteger(act.index) && act.index >= 0 ? act.index : null,
    label: String(act.label || "").slice(0, 60),
    action,
    value: value.slice(0, 2000),
    trigger: trigger ? { agent: trigger.agent, prompt: trigger.prompt, url: trigger.url } : null,
    style: String(act.style || ""),
  };
}

// ─── Action buttons ─────────────────────────────────────────────────────────

const BUTTON_STYLES = new Set(["primary", "secondary", "danger"]);

// ─── Subworker triggers ─────────────────────────────────────────────────────
//
// A card can carry `elia-subworker-trigger:<agent>?prompt=…&url=…` as a link
// or a button. Clicking it must NOT open a browser: it calls the EliaTopBar
// local endpoint (127.0.0.1:5790), which routes the run exactly like the menu
// does — `devin acp` when a Devin model is configured, the Bun bridge
// otherwise. If EliaTopBar is not running, the same call falls back to the Bun
// bridge on 5656 (same trigger, minus the Devin routing).
//
// The prompt is percent-encoded. `+` is decoded as a space by URLSearchParams,
// so a literal plus must be written `%2B`.
const TRIGGER_SCHEME = "elia-subworker-trigger:";
const TOPBAR_TRIGGER_URL = process.env.ELIA_TOPBAR_TRIGGER_URL || "http://127.0.0.1:5790";
const BUN_CONTROL_URL = process.env.ELIA_CONTROL_URL || "http://127.0.0.1:5656";
const AGENT_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/i;

function normalizeTrigger(raw) {
  if (!raw || typeof raw !== "object") return null;
  const agent = String(raw.agent || "").trim();
  if (!AGENT_RE.test(agent)) return null;
  let prompt = String(raw.prompt == null ? "" : raw.prompt);
  if (prompt.length > 16000) prompt = prompt.slice(0, 16000);
  let url = String(raw.url || "").trim();
  if (url && !/^https?:\/\//i.test(url)) url = "";
  return { agent, prompt, url };
}

function parseTriggerHref(href) {
  const text = String(href || "").trim();
  if (!text.toLowerCase().startsWith(TRIGGER_SCHEME)) return null;
  let rest = text.slice(TRIGGER_SCHEME.length);
  if (rest.startsWith("//")) rest = rest.slice(2);
  const queryAt = rest.indexOf("?");
  const pathAgent = queryAt === -1 ? rest : rest.slice(0, queryAt);
  const query = queryAt === -1 ? "" : rest.slice(queryAt + 1);
  let params;
  try { params = new URLSearchParams(query); } catch (_) { return null; }
  let agent = (params.get("agent") || pathAgent || "").trim();
  try { agent = decodeURIComponent(agent); } catch (_) { /* keep raw */ }
  return normalizeTrigger({
    agent,
    prompt: params.get("prompt") || "",
    url: params.get("url") || params.get("open") || "",
  });
}

let tokenCache = { value: "", at: 0 };
function eliaToken() {
  if (process.env.ELIA_AUTH_TOKEN) return process.env.ELIA_AUTH_TOKEN.trim();
  if (tokenCache.value && Date.now() - tokenCache.at < 60_000) return tokenCache.value;
  try {
    const envPath = path.join(os.homedir(), "Documents", "subworker-opencode-rust", ".env");
    const text = fs.readFileSync(envPath, "utf8");
    const match = /^\s*ELIA_AUTH_TOKEN\s*=\s*(.+?)\s*$/m.exec(text);
    if (match) {
      tokenCache = { value: match[1].trim().replace(/^["']|["']$/g, ""), at: Date.now() };
      return tokenCache.value;
    }
  } catch (_) { /* no .env: the bridge will answer 401 */ }
  return "";
}

function postTrigger(base, agent, prompt, timeoutMs = 6000) {
  return new Promise((resolve) => {
    let url;
    try {
      url = new URL(base.replace(/\/+$/, "") + "/trigger/" + encodeURIComponent(agent));
    } catch (err) {
      return resolve({ ok: false, error: String(err) });
    }
    const token = eliaToken();
    const body = JSON.stringify({ prompt: prompt || "" });
    const headers = {
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(body),
    };
    if (token) {
      headers.Authorization = "Bearer " + token;
      headers["X-Elia-Token"] = token;
    }
    const req = http.request({
      hostname: url.hostname,
      port: url.port || 80,
      path: url.pathname + url.search,
      method: "POST",
      headers,
      timeout: timeoutMs,
    }, (res) => {
      let text = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => {
        text += chunk;
        if (text.length > 64 * 1024) req.destroy();
      });
      res.on("end", () => {
        let parsed = null;
        try { parsed = JSON.parse(text); } catch (_) { /* keep text */ }
        resolve({
          ok: res.statusCode >= 200 && res.statusCode < 300,
          status: res.statusCode,
          body: parsed || text.slice(0, 300),
        });
      });
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", (err) => resolve({ ok: false, error: String(err && err.message ? err.message : err) }));
    req.write(body);
    req.end();
  });
}

async function triggerSubworker(raw) {
  const payload = normalizeTrigger(raw);
  if (!payload) return { ok: false, error: "invalid trigger payload" };

  const topbar = await postTrigger(TOPBAR_TRIGGER_URL, payload.agent, payload.prompt);
  let result = topbar;
  let via = "topbar";

  // EliaTopBar down or built without the endpoint: the Bun bridge is the same
  // trigger path without the Devin routing. A 401 is not retried — the token
  // is the same for both and a second call would fail identically.
  if (!topbar.ok && (topbar.error || topbar.status === 404 || topbar.status === 503)) {
    const bun = await postTrigger(BUN_CONTROL_URL, payload.agent, payload.prompt);
    if (bun.ok || !topbar.error) {
      result = bun;
      via = "bun";
    }
  }

  if (result.ok) {
    if (payload.url) {
      try { shell.openExternal(payload.url); } catch (_) { /* browser refused */ }
    }
    return {
      ok: true,
      agent: payload.agent,
      via,
      routed: (result.body && result.body.routed) || via,
      status: result.status,
    };
  }
  const detail = result.body && (result.body.error || result.body.message);
  return {
    ok: false,
    agent: payload.agent,
    via,
    status: result.status,
    error: String(detail || result.error || "trigger failed").slice(0, 120),
  };
}

ipcMain.handle("subworker-trigger", (_event, payload) => triggerSubworker(payload));

/**
 * Normalise the `buttons` payload into at most 4 safe entries.
 * Accepted shapes, per entry:
 *   {"label": "Open the thread", "url": "https://…"}  → default browser
 *   {"label": "Copy SN", "copy": "SN123"}             → clipboard
 *   {"label": "Close"}                                → dismiss the card
 *   "Label | https://… | primary"                     → one-line form
 * A url that is not http(s) is dropped: a popup must never be able to launch
 * an arbitrary protocol handler from a payload built by a model.
 */
function sanitizeButtons(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  for (const raw of list) {
    if (out.length >= 4) break;
    let label = "", action = "dismiss", value = "", style = "", trigger = null;
    if (typeof raw === "string") {
      const parts = raw.split("|").map((s) => s.trim());
      label = parts[0] || "";
      const target = parts[1] || "dismiss";
      style = (parts[2] || "").toLowerCase();
      if (target.toLowerCase().startsWith(TRIGGER_SCHEME)) { action = "trigger"; value = target; }
      else if (/^https?:\/\//i.test(target)) { action = "open"; value = target; }
      else if (/^copy:/i.test(target)) { action = "copy"; value = target.slice(5).trim(); }
      else if (target && target !== "dismiss") { action = "copy"; value = target; }
    } else if (raw && typeof raw === "object") {
      label = String(raw.label || "").trim();
      style = String(raw.style || "").toLowerCase();
      if (raw.trigger && typeof raw.trigger === "object") {
        trigger = normalizeTrigger(raw.trigger);
        if (trigger) { action = "trigger"; }
        else continue;
      } else if (raw.url && String(raw.url).toLowerCase().startsWith(TRIGGER_SCHEME)) {
        action = "trigger"; value = String(raw.url);
      } else if (raw.url) { action = "open"; value = String(raw.url); }
      else if (raw.copy != null) { action = "copy"; value = String(raw.copy); }
      else if (raw.action === "open" && raw.value) { action = "open"; value = String(raw.value); }
      else if (raw.action === "trigger" && raw.value) { action = "trigger"; value = String(raw.value); }
      else if (raw.action === "copy" && raw.value != null) { action = "copy"; value = String(raw.value); }
    }
    label = label.slice(0, 60);
    if (!label) continue;
    if (!BUTTON_STYLES.has(style)) style = "";
    if (action === "open" && !/^https?:\/\//i.test(value)) continue;
    if (action === "trigger" && !trigger && !parseTriggerHref(value)) continue;
    if (action === "copy") value = value.slice(0, 2000);
    out.push({ label, action, value, trigger, style });
  }
  return out;
}

function createPopup(data) {
  const id = nextId++;
  const mode = data.mode === "docs" ? "docs" : "notify";
  const level = LEVELS.has(data.level) ? data.level : "info";
  const duration = Math.min(Math.max(Number(data.duration) || (mode === "docs" ? 30 : 8), 3), 300);
  const width = WIDTHS[mode];
  const display = resolveDisplay(data.screen);
  const displayId = display.id;

  const rawAnswerFile = data.answer_file == null ? "" : String(data.answer_file).trim();
  const answerFile = normalizeAnswerFile(rawAnswerFile);
  if (rawAnswerFile && !answerFile) {
    throw new Error("answer_file must be an absolute path (or start with ~/)");
  }
  // A stale answer from a previous question must never be read as this one's.
  if (answerFile) clearAnswerFile(answerFile);

  const win = new BrowserWindow({
    width,
    height: 160,
    show: false,
    frame: false,
    transparent: true,
    vibrancy: "under-window",
    visualEffectState: "active",
    backgroundColor: "#00000000",
    resizable: false,
    movable: true,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    focusable: true,
    alwaysOnTop: true,
    hasShadow: true,
    roundedCorners: true,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      preload: path.join(__dirname, "preload.js"),
    },
  });
  win.setAlwaysOnTop(true, "floating");

  // Un lien cliqué dans une carte doit ouvrir le navigateur par défaut, là où les sessions
  // de Wael sont déjà ouvertes. Sans ce handler, Electron ouvre une BrowserWindow interne
  // sans aucun cookie : le bouton mène à une page déconnectée.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (String(url).toLowerCase().startsWith(TRIGGER_SCHEME)) {
      triggerSubworker(parseTriggerHref(url) || {});
      return { action: "deny" };
    }
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  // A link without target="_blank" would navigate the card itself; keep the
  // trigger scheme and the browser handoff identical to the popup path.
  win.webContents.on("will-navigate", (event, url) => {
    if (String(url).toLowerCase().startsWith(TRIGGER_SCHEME)) {
      event.preventDefault();
      triggerSubworker(parseTriggerHref(url) || {});
    } else if (/^https?:\/\//i.test(url)) {
      event.preventDefault();
      shell.openExternal(url);
    }
  });

  const item = { win, height: 160, id, displayId, col: 0, title: String(data.title || ""), mode, source: String(data.source || ""), answerFile, answered: false };
  const stack = getStack(displayId);
  stack.push(item);

  win.on("closed", () => {
    writeAnswer(item, "closed", null);
    removeFromStack(item);
  });

  win.webContents.on("did-finish-load", () => {
    win.webContents.send("popup-data", { id, mode, level, duration, title: data.title || "", message: data.message || "", markdown: data.markdown || "", format: data.format === "html" ? "html" : "markdown", source: data.source || "", screen: displayId, buttons: sanitizeButtons(data.buttons) });
  });

  const onHeight = (_e, h) => {
    if (win.isDestroyed()) return;
    const area = display.workArea;
    const maxH = Math.floor(area.height * 0.72);
    const height = Math.min(Math.max(Math.round(h), 90), maxH);
    item.height = height;
    win.setContentSize(width, height);
    win.showInactive();
    repositionStack(displayId);
    setTimeout(() => {
      if (!win.isDestroyed()) {
        writeAnswer(item, "timeout", null);
        closePopup(item);
      }
    }, duration * 1000);
  };
  win.webContents.on("ipc-message", (e, ch, ...args) => {
    if (ch === "content-height") {
      const h = args[0];
      if (h === -1) {
        // A close-button click, a click on a notify card, or a dismiss button.
        // A dismiss button already wrote its "button" answer; this is a no-op then.
        writeAnswer(item, "dismissed", null);
        return closePopup(item);
      }
      onHeight(e, h);
    } else if (ch === "button-action") {
      const act = args[0] || {};
      writeAnswer(item, "button", buttonAnswer(act));
      const value = act.value == null ? "" : String(act.value);
      if (act.action === "open" && /^https?:\/\//i.test(value)) {
        shell.openExternal(value);
      } else if (act.action === "copy" && value) {
        clipboard.writeText(value.slice(0, 2000));
      }
    }
  });

  win.loadFile(path.join(__dirname, "popup.html"));
  return { id, displayId, label: display.label };
}

function dismissAll() {
  for (const stack of stacks.values()) {
    for (const item of [...stack]) {
      writeAnswer(item, "dismissed", null);
      closePopup(item);
    }
  }
}

// ─── HTTP server ────────────────────────────────────────────────────────────

function readBody(req) {
  return new Promise((resolve, reject) => {
    let buf = "";
    req.on("data", (c) => {
      buf += c;
      if (buf.length > 512 * 1024) reject(new Error("payload too large"));
    });
    req.on("end", () => resolve(buf));
    req.on("error", reject);
  });
}

const server = http.createServer(async (req, res) => {
  const send = (code, obj) => {
    res.writeHead(code, { "Content-Type": "application/json" });
    res.end(JSON.stringify(obj));
  };
  try {
    if (req.method === "GET" && req.url === "/health") {
      return send(200, { ok: true, popups: [...stacks.values()].reduce((n, s) => n + s.length, 0), displays: allDisplays().length });
    }
    if (req.method === "GET" && req.url === "/screens") {
      return send(200, { ok: true, displays: allDisplays(), focused: focusedDisplay() ? focusedDisplay().id : null });
    }
    if (req.method === "GET" && req.url === "/focused_screen") {
      const d = focusedDisplay();
      return send(200, { ok: true, display: d ? displayInfo(d, d.id) : null });
    }
    if (req.method === "POST" && req.url === "/popup") {
      const data = JSON.parse((await readBody(req)) || "{}");
      if (!data.title && !data.message && !data.markdown) return send(400, { ok: false, error: "empty popup" });
      return send(200, { ok: true, ...createPopup(data) });
    }
    if (req.method === "POST" && req.url === "/dismiss_all") {
      dismissAll();
      return send(200, { ok: true });
    }
    return send(404, { ok: false, error: "not found" });
  } catch (err) {
    return send(400, { ok: false, error: String(err && err.message ? err.message : err) });
  }
});

// ─── App lifecycle ──────────────────────────────────────────────────────────

app.whenReady().then(() => {
  if (process.platform === "darwin" && app.dock) app.dock.hide();
  nativeTheme.themeSource = "dark";

  server.on("error", (err) => {
    console.error("[daemon] server error:", err.message);
    app.exit(err.code === "EADDRINUSE" ? 0 : 1);
  });

  server.listen(PORT, "127.0.0.1", () => {
    console.log(`[daemon] listening on 127.0.0.1:${PORT}`);
  });
});

app.on("window-all-closed", () => {
  // Stay alive: this is a daemon, not a regular app.
});
