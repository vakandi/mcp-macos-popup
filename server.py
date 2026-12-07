#!/usr/bin/env python3
"""
macos-popup MCP Server
Affiche des popups Electron élégants sur l'écran du Mac pour notifier
Wael d'informations (notifications rapides ou docs popups avec markdown).

Architecture:
  - Ce serveur MCP (stdio) reçoit les appels d'outils.
  - Il POST le payload vers un daemon Electron local (127.0.0.1:5789).
  - Le daemon est spawné automatiquement s'il n'est pas déjà lancé.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parent
ELECTRON_BIN = PROJECT_DIR / "node_modules" / ".bin" / "electron"
PORT = int(os.environ.get("POPUP_PORT", "5789"))
BASE = f"http://127.0.0.1:{PORT}"

LEVELS = ("info", "success", "warning", "error")

# Shared schema fragment: action buttons available on both cards.
BUTTONS_SCHEMA = {
    "type": "array",
    "maxItems": 4,
    "description": (
        "Action buttons rendered under the card. An entry is either an object or a "
        "one-line string:\n"
        "  {\"label\": \"Open the thread\", \"url\": \"https://...\"}  -> opens the default "
        "browser, where the session is already logged in\n"
        "  {\"label\": \"Copy SN\", \"copy\": \"SN123456\"}           -> copies to the clipboard\n"
        "  {\"label\": \"Confirm\", \"trigger\": {\"agent\": \"refund-ops\", \"prompt\": \"...\"}} "
        "-> triggers a subworker through EliaTopBar (Devin or Bun bridge, following the agent config)\n"
        "  {\"label\": \"Confirm\", \"url\": \"elia-subworker-trigger:refund-ops?prompt=...\"} -> same\n"
        "  {\"label\": \"Close\"}                                     -> dismisses the card\n"
        "  \"Label | https://... | primary\"                          -> same thing, one line\n"
        "  \"Confirm | elia-subworker-trigger:refund-ops?prompt=... | primary\" -> trigger, one line\n"
        "Optional style: primary | secondary | danger (the first button defaults to primary). "
        "A button is how a card becomes actionable: show_popup renders plain text, so use "
        "show_docs or this array when Wael has to click something. A trigger button IS the "
        "confirmation: it sends the prompt to the named agent, and the card animates while the "
        "call runs. Everything the agent must learn has to be written in the card itself."
    ),
    "items": {
        "oneOf": [
            {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "Button text, 40 chars max"},
                    "url": {"type": "string", "description": "http(s) URL opened in the default browser, or an elia-subworker-trigger: href"},
                    "copy": {"type": "string", "description": "Text copied to the clipboard"},
                    "trigger": {
                        "type": "object",
                        "description": "Trigger a subworker on click. The prompt is passed verbatim; the run routes through EliaTopBar so Devin/opencode follows the agent config.",
                        "properties": {
                            "agent": {"type": "string", "description": "Subworker name, e.g. gilfoyle, refund-ops, deploymates-watch"},
                            "prompt": {"type": "string", "description": "Prompt sent to the agent (max 16000 chars)"},
                            "url": {"type": "string", "description": "Optional http(s) URL opened after the trigger is accepted"},
                        },
                        "required": ["agent"],
                    },
                    "action": {"type": "string", "enum": ["open", "copy", "trigger", "dismiss"], "description": "Alternative to url/copy/trigger"},
                    "value": {"type": "string", "description": "Target for action=open|copy, or an elia-subworker-trigger: href for action=trigger"},
                    "style": {"type": "string", "enum": ["primary", "secondary", "danger"]},
                },
                "required": ["label"],
            },
            {"type": "string", "description": "One-line form: \"Label | url-or-copy:value-or-trigger-href | style\""},
        ]
    },
}


def _buttons(args: dict) -> list | None:
    raw = args.get("buttons")
    return raw if isinstance(raw, list) and raw else None


# ─── Answer files ───────────────────────────────────────────────────────────
#
# A card that carries `answer_file` AND at least one real button is a question:
# it leaves one JSON object on disk when resolved (the clicked button, or reason
# "dismissed" / "timeout" / "closed"), and the show_* call blocks by default
# until that file appears, then returns it in the tool result. Without a button
# there is nothing to answer: the call returns immediately and the agent keeps
# working. `get_answer` reads the same file later for the opt-out path.

MAX_WAIT_SECONDS = 300.0
ANSWER_GRACE = 2.0
ANSWER_POLL_INTERVAL = 0.25
BUTTON_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})[ \t]*buttons[ \t]*$", re.MULTILINE)

ANSWER_PROPERTIES = {
    "answer_file": {
        "type": "string",
        "description": (
            "Absolute path (or ~/...) of a JSON file that receives the answer. Pair it with "
            "at least one real button: the daemon clears the file when the card appears, then "
            "writes it atomically exactly once on a button click (reason 'button' with "
            "index/label/action/value/trigger/style), on dismissal ('dismissed'), on duration "
            "expiry ('timeout'), or on an unexpected window close ('closed'). Without a button "
            "the call returns immediately and only a dismissal/timeout can ever be written. "
            "Use a fresh path per question."
        ),
    },
    "wait_seconds": {
        "type": "number",
        "description": (
            "Requires answer_file and at least one real button. With a button, the call "
            "blocks by default: omit it and the wait follows the card's duration, so one call "
            "returns the clicked answer or the timeout. Pass 0 to return immediately; a "
            "positive value sets the card's lifetime only when `duration` is omitted. With "
            "`duration` present, `duration` wins and the wait is `duration` + 2 s. Without a "
            "button the call always returns immediately, because "
            "there is no answer to wait for. On get_answer, 0 checks now and a positive value "
            "blocks up to that many seconds."
        ),
    },
}


def _answer_file(args: dict[str, Any]) -> tuple[str | None, str | None]:
    """Resolve `answer_file` to an absolute path. Returns (path, error)."""
    raw = args.get("answer_file")
    if raw is None:
        return None, None
    text = str(raw).strip()
    if not text:
        return None, None
    if text == "~" or text.startswith("~/"):
        text = os.path.expanduser(text)
    if not os.path.isabs(text):
        return None, f"Error: answer_file must be an absolute path (or start with ~/), got {text!r}"
    if len(text) > 1024:
        return None, "Error: answer_file path is too long (1024 chars max)"
    return text, None


def _wait_seconds(args: dict[str, Any]) -> float:
    try:
        value = float(args.get("wait_seconds", 0) or 0)
    except (TypeError, ValueError):
        value = 0.0
    return max(0.0, min(value, MAX_WAIT_SECONDS))


def _duration(args: dict[str, Any], default: float) -> float:
    """Resolve the card duration with the same 3–300 clamp as the daemon."""
    raw = args.get("duration", default)
    if raw is None or str(raw).strip() == "":
        raw = default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = default
    return max(3.0, min(value, 300.0))


def _has_answer_buttons(args: dict[str, Any], body: str = "") -> bool:
    """True when the card carries at least one real, labelled button.

    `show_docs` also renders a fenced ```buttons block into real buttons, so that
    fence counts for the blocking decision even without the `buttons` parameter.
    """
    raw = _buttons(args) or []
    for item in raw:
        if isinstance(item, str):
            if item.split("|", 1)[0].strip():
                return True
        elif isinstance(item, dict):
            if str(item.get("label", "")).strip():
                return True
    return bool(BUTTON_FENCE_RE.search(body or ""))


def _timing(
    args: dict[str, Any],
    default_duration: float,
    answer_file: str | None,
    has_buttons: bool,
) -> tuple[float, float]:
    """Return (duration, wait_seconds) for a card.

    Only a card with an answer file AND a button is a question. Then the call
    blocks by default until the card's own timeout writes the answer: the card
    lives `duration`, the call waits `duration + grace`. `wait_seconds` can set
    the duration when `duration` is omitted; an explicit `wait_seconds: 0` keeps
    fire-and-forget mode.

    No button means nothing to answer. The call returns immediately even if an
    answer file was supplied, so the agent continues its work instead of waiting
    for a dismissal/timeout that carries no user answer.
    """
    wait_given = args.get("wait_seconds") is not None and str(args.get("wait_seconds")).strip() != ""
    wait_value = _wait_seconds(args)
    duration_given = args.get("duration") is not None and str(args.get("duration")).strip() != ""
    interactive = bool(answer_file and has_buttons)

    if interactive and wait_given and wait_value > 0 and not duration_given:
        duration = max(3.0, min(wait_value, MAX_WAIT_SECONDS))
    else:
        duration = _duration(args, default_duration)

    if not interactive:
        return duration, 0.0
    if wait_given and wait_value <= 0:
        return duration, 0.0
    return duration, min(duration + ANSWER_GRACE, MAX_WAIT_SECONDS)


def _read_answer(path: str) -> dict | None:
    """Return the parsed answer, or None when it does not exist / is not ready."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {"value": data}
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return None
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None


def _await_answer(path: str, seconds: float) -> dict | None:
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        data = _read_answer(path)
        if data is not None:
            return data
        if time.monotonic() >= deadline:
            return None
        time.sleep(ANSWER_POLL_INTERVAL)


def _answer_suffix(path: str | None, wait_seconds: float) -> str:
    """Text appended to a show_* result when the card carries an answer file."""
    if not path:
        return ""
    if wait_seconds <= 0:
        return f"\nAnswer file: {path}"
    data = _await_answer(path, wait_seconds)
    if data is None:
        return (
            f"\nAnswer file: {path}\n"
            f"No answer after {wait_seconds:g}s — the card may still be open. "
            "Read it later with get_answer."
        )
    return (
        f"\nAnswer file: {path}\nAnswer received:\n"
        + json.dumps(data, ensure_ascii=False, indent=2)
    )


# A card is a glance, not a data dump. 400k chars is already ~10x a full screen;
# beyond that the payload is a mistake (or a file pasted by accident).
MAX_DOC_CHARS = 400_000


def _doc_payload(args: dict[str, Any]) -> tuple[str, str, str | None]:
    """Resolve the document format and body. Markdown is the default; HTML is opt-in.

    Returns (format, body, error). `format` wins over the presence of `html`:
    an explicit `markdown` stays markdown even if `html` is set.
    """
    raw_fmt = args.get("format")
    if raw_fmt is None or str(raw_fmt).strip() == "":
        fmt = "html" if args.get("html") else "markdown"
    else:
        fmt = str(raw_fmt).strip().lower()
    if fmt not in ("markdown", "html"):
        return "markdown", "", f"Error: format must be 'markdown' or 'html' (got {fmt!r})"
    body = args.get("html") if fmt == "html" and args.get("html") is not None else args.get("markdown")
    body = str(body or "")
    if len(body) > MAX_DOC_CHARS:
        return fmt, "", f"Error: document too large ({len(body)} chars, max {MAX_DOC_CHARS})"
    return fmt, body, None

# ─── MCP Protocol Helpers ───────────────────────────────────────────────────


def mcp_send(data: dict) -> None:
    sys.stdout.write(json.dumps(data) + "\n")
    sys.stdout.flush()


def mcp_log(msg: str) -> None:
    print(f"[macos-popup] {msg}", file=sys.stderr, flush=True)


# ─── Daemon management ──────────────────────────────────────────────────────


def _http(method: str, path: str, payload: dict | None = None, timeout: float = 3.0) -> dict:
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _daemon_running() -> bool:
    try:
        return bool(_http("GET", "/health", timeout=1.0).get("ok"))
    except Exception:
        return False


def _spawn_daemon() -> None:
    if not ELECTRON_BIN.exists():
        raise RuntimeError(
            f"Electron binary not found at {ELECTRON_BIN}. "
            f"Run: cd {PROJECT_DIR} && npm install"
        )
    subprocess.Popen(
        [str(ELECTRON_BIN), str(PROJECT_DIR / "main.js")],
        cwd=str(PROJECT_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def _ensure_daemon() -> None:
    if _daemon_running():
        return
    _spawn_daemon()
    # Electron cold start can take a few seconds.
    deadline = time.time() + 20
    while time.time() < deadline:
        if _daemon_running():
            return
        time.sleep(0.4)
    raise RuntimeError("Electron popup daemon did not come up within 20s")


# ─── Sound ──────────────────────────────────────────────────────────────────
#
# Every card is announced by a short chime so a popup that lands off-screen
# (another display, another Space) is not silent. The sound is fire-and-forget:
# `afplay` runs in its own session, the tool call never waits on it, and the
# answer/wait path below is untouched.
#
#   POPUP_SOUND=off        silence everything (on|off, default on)
#   POPUP_SOUND_FILE=...   any file afplay understands; default sound/default.wav

SOUND_DEFAULT = PROJECT_DIR / "sound" / "default.wav"
_SOUND_OFF = {"0", "off", "false", "no", "none", "disabled", "mute", "muted"}


def _sound_enabled() -> bool:
    return os.environ.get("POPUP_SOUND", "on").strip().lower() not in _SOUND_OFF


def _sound_file() -> Path | None:
    raw = os.environ.get("POPUP_SOUND_FILE", "").strip()
    path = Path(raw).expanduser() if raw else SOUND_DEFAULT
    return path if path.is_file() else None


def _play_sound() -> None:
    """Announce a card. Never raises, never blocks the caller."""
    if not _sound_enabled():
        return
    path = _sound_file()
    if path is None:
        mcp_log(f"sound: no playable file (POPUP_SOUND_FILE={os.environ.get('POPUP_SOUND_FILE', '')!r})")
        return
    try:
        subprocess.Popen(
            ["afplay", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception as e:
        mcp_log(f"sound: cannot play {path}: {e}")


def _deliver(path: str, payload: dict) -> dict:
    try:
        _ensure_daemon()
        result = _http("POST", path, payload)
        if path == "/popup" and result.get("ok"):
            _play_sound()
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─── Tool handlers ──────────────────────────────────────────────────────────


def handle_show_popup(args: dict[str, Any]) -> dict:
    title = str(args.get("title", "")).strip()
    message = str(args.get("message", ""))
    level = args.get("level", "info")
    source = str(args.get("source", "Elia"))
    screen = args.get("screen")

    if not title and not message:
        return {"content": [{"type": "text", "text": "Error: title or message required"}], "isError": True}
    if level not in LEVELS:
        level = "info"

    answer_file, answer_error = _answer_file(args)
    if answer_error:
        return {"content": [{"type": "text", "text": answer_error}], "isError": True}
    if _wait_seconds(args) > 0 and not answer_file:
        return {"content": [{"type": "text", "text": "Error: wait_seconds requires answer_file"}], "isError": True}
    duration, wait_seconds = _timing(args, 8, answer_file, _has_answer_buttons(args))

    result = _deliver("/popup", {
        "mode": "notify",
        "title": title or "Notification",
        "message": message,
        "level": level,
        "duration": duration,
        "source": source,
        "screen": screen,
        "buttons": _buttons(args),
        "answer_file": answer_file,
    })
    text = "Popup displayed on screen." if result.get("ok") else f"Failed: {result.get('error')}"
    if result.get("ok"):
        text += _answer_suffix(answer_file, wait_seconds)
    return {"content": [{"type": "text", "text": text}], "isError": not result.get("ok", False)}


def handle_show_docs(args: dict[str, Any]) -> dict:
    title = str(args.get("title", "")).strip()
    fmt, body, fmt_error = _doc_payload(args)
    if fmt_error:
        return {"content": [{"type": "text", "text": fmt_error}], "isError": True}
    level = args.get("level", "info")
    source = str(args.get("source", "Elia"))
    screen = args.get("screen")

    if not title and not body:
        return {"content": [{"type": "text", "text": "Error: title or content required"}], "isError": True}
    if level not in LEVELS:
        level = "info"

    answer_file, answer_error = _answer_file(args)
    if answer_error:
        return {"content": [{"type": "text", "text": answer_error}], "isError": True}
    if _wait_seconds(args) > 0 and not answer_file:
        return {"content": [{"type": "text", "text": "Error: wait_seconds requires answer_file"}], "isError": True}
    duration, wait_seconds = _timing(
        args, 30, answer_file, _has_answer_buttons(args, body if fmt == "markdown" else "")
    )

    result = _deliver("/popup", {
        "mode": "docs",
        "format": fmt,
        "title": title or "Documentation",
        "markdown": body,
        "level": level,
        "duration": duration,
        "source": source,
        "screen": screen,
        "buttons": _buttons(args),
        "answer_file": answer_file,
    })
    kind = "HTML" if fmt == "html" else "Docs"
    text = f"{kind} popup displayed on screen." if result.get("ok") else f"Failed: {result.get('error')}"
    if result.get("ok"):
        text += _answer_suffix(answer_file, wait_seconds)
    return {"content": [{"type": "text", "text": text}], "isError": not result.get("ok", False)}


def handle_show_html(args: dict[str, Any]) -> dict:
    """show_html is show_docs with format=html — same card, same buttons."""
    forwarded = dict(args)
    forwarded["format"] = "html"
    if "html" not in forwarded and "markdown" in forwarded:
        forwarded["html"] = forwarded["markdown"]
    return handle_show_docs(forwarded)


def handle_dismiss_all(args: dict[str, Any]) -> dict:
    result = _deliver("/dismiss_all", {})
    text = "All popups dismissed." if result.get("ok") else f"Failed: {result.get('error')}"
    return {"content": [{"type": "text", "text": text}], "isError": not result.get("ok", False)}


def handle_list_screens(args: dict[str, Any]) -> dict:
    try:
        _ensure_daemon()
        result = _http("GET", "/screens", timeout=3.0)
    except Exception as e:
        return {"content": [{"type": "text", "text": f"Failed: {e}"}], "isError": True}
    displays = result.get("displays", [])
    focused = result.get("focused")
    lines = []
    for d in displays:
        marks = []
        if d.get("primary"):
            marks.append("primary")
        if d.get("focused"):
            marks.append("focused")
        suffix = f" ({', '.join(marks)})" if marks else ""
        lines.append(f"- {d.get('id')}: {d.get('label')}{suffix} — {d.get('workArea', {}).get('width')}x{d.get('workArea', {}).get('height')}")
    text = "Screens:\n" + "\n".join(lines) + f"\nFocused screen id: {focused}"
    return {"content": [{"type": "text", "text": text}]}


def handle_get_focused_screen(args: dict[str, Any]) -> dict:
    try:
        _ensure_daemon()
        result = _http("GET", "/focused_screen", timeout=3.0)
    except Exception as e:
        return {"content": [{"type": "text", "text": f"Failed: {e}"}], "isError": True}
    display = result.get("display") or {}
    text = (
        f"Focused screen: {display.get('id')} — {display.get('label')}\n"
        f"Work area: {display.get('workArea', {}).get('width')}x{display.get('workArea', {}).get('height')}\n"
        f"Primary: {display.get('primary')}"
    )
    return {"content": [{"type": "text", "text": text}]}


def handle_get_answer(args: dict[str, Any]) -> dict:
    """Read the answer file, optionally waiting for it to appear."""
    path, error = _answer_file(args)
    if error:
        return {"content": [{"type": "text", "text": error}], "isError": True}
    if not path:
        return {"content": [{"type": "text", "text": "Error: answer_file is required"}], "isError": True}

    wait_seconds = _wait_seconds(args)
    data = _await_answer(path, wait_seconds) if wait_seconds > 0 else _read_answer(path)
    if data is None:
        waited = f" after {wait_seconds:g}s" if wait_seconds > 0 else ""
        return {
            "content": [{
                "type": "text",
                "text": f"Pending: no answer written yet{waited}.\nFile: {path}",
            }],
        }
    return {
        "content": [{
            "type": "text",
            "text": "Answer:\n" + json.dumps(data, ensure_ascii=False, indent=2),
        }],
    }


# ─── Tool definitions ───────────────────────────────────────────────────────

TOOLS: dict[str, dict] = {
    "show_popup": {
        "name": "show_popup",
        "description": (
            "Show a quick notification popup on Wael's macOS screen via a native "
            "Electron window (dark glassy card, top-right, auto-dismiss). Use it to "
            "alert Wael of important information: task done, deploy finished, error "
            "found, etc. Add `buttons` to make the card actionable: a button can open "
            "an http(s) URL in his real browser (where his sessions are logged in), copy "
            "a value to the clipboard, trigger a subworker with a prompt, or dismiss the "
            "card. A trigger uses the `elia-subworker-trigger:` scheme (or a `trigger` "
            "object) and calls EliaTopBar, which routes to Devin or the Bun bridge "
            "following the agent config. The message body stays plain text — for a link "
            "inside the text or a markdown report, use show_docs.\n"
            "ANSWERS: pass `answer_file` (absolute JSON path) together with at least one "
            "button and every click is written to that file. With a button, the call blocks "
            "by default until the card is answered or its duration expires, and returns the "
            "answer in the tool result — one call, no polling, that is how the card becomes "
            "a real question or a permission request. `wait_seconds` sets the timeout and, "
            "when `duration` is omitted, the card lifetime; `wait_seconds: 0` returns "
            "immediately. Without a button, answer_file is pointless for a decision and the "
            "call returns immediately so the agent keeps working."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short bold title of the popup"},
                "message": {"type": "string", "description": "Notification body text (plain text)"},
                "level": {
                    "type": "string",
                    "enum": list(LEVELS),
                    "description": "Visual severity: info (blue), success (green), warning (orange), error (red)",
                },
                "duration": {"type": "number", "description": "Seconds before auto-dismiss (default 8, max 300)"},
                "source": {"type": "string", "description": "Origin chip label, e.g. 'Gilfoyle', 'Deploy'"},
                "screen": {"type": ["string", "number", "null"], "description": "Display id, index, label, 'primary', or 'focused'. Omit for primary."},
                "buttons": BUTTONS_SCHEMA,
                **ANSWER_PROPERTIES,
            },
            "required": ["title"],
        },
        "handler": handle_show_popup,
    },
    "show_docs": {
        "name": "show_docs",
        "description": (
            "Show a larger documentation-style popup on Wael's macOS screen. Renders "
            "MARKDOWN by default (headings, lists, tables, nested quotes, code, mermaid "
            "diagrams, buttons). Use it to surface rich information: a summary report, API "
            "results, a changelog, key findings. Stays longer on screen than show_popup.\n"
            "FORMAT: markdown is the default and covers 95% of cards. Pass "
            "format=\"html\" ONLY when the card must lay something out visually — KPI tiles, "
            "multi-column dashboards, inline SVG charts, progress bars, comparison grids. "
            "HTML is sanitized: only a whitelist of tags and CSS properties survives, no "
            "script, no iframe, no form, no external stylesheet, no url() in styles.\n"
            "BUTTONS: a fenced block tagged `buttons` renders real action buttons in place, "
            "one per line, e.g. ```buttons\\nOpen the thread | https://example.com\\nCopy SN | "
            "copy:SN123\\nClose\\n```. The same buttons can also be passed through the "
            "`buttons` parameter. A markdown [link](url) is clickable too and opens the "
            "default browser, but a button is louder and survives a 480px card better.\n"
            "TRIGGER: a link or button whose target starts with `elia-subworker-trigger:` "
            "does not open a browser. Grammar: "
            "`elia-subworker-trigger:<agent>?prompt=<percent-encoded>&url=<optional http(s)>`. "
            "Clicking sends the prompt to the named subworker through EliaTopBar (Devin or "
            "the Bun bridge, following the agent config) and animates the button. Use it to "
            "make Wael confirm a next action with one click: the prompt must be explicit and "
            "self-contained, because the agent receives exactly that text. Percent-encode the "
            "prompt (spaces %20, `+` %2B, `)` %29 in Markdown links).\n"
            "ANSWERS: pass `answer_file` (absolute JSON path) with at least one button (the "
            "`buttons` parameter or a ```buttons fence in the Markdown) and the clicked button "
            "is written there as JSON. With a button, the call blocks by default until the "
            "answer or the card's duration expires and returns it — the one-call pattern for "
            "asking Wael a question or a permission. `wait_seconds` sets the timeout and, when "
            "`duration` is omitted, the card lifetime; `wait_seconds: 0` returns immediately. "
            "Without a button the call returns immediately: no answer could arrive."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Title of the docs card"},
                "markdown": {"type": "string", "description": "Content to render — Markdown by default, an HTML fragment when format='html'"},
                "format": {
                    "type": "string",
                    "enum": ["markdown", "html"],
                    "description": "Rendering mode. Default 'markdown'. 'html' is sanitized and meant for layouts, KPI tiles, SVG charts and dashboards.",
                },
                "html": {"type": "string", "description": "Alternative to `markdown` when format='html' (equivalent, clearer at call site)"},
                "level": {
                    "type": "string",
                    "enum": list(LEVELS),
                    "description": "Accent color: info/success/warning/error",
                },
                "duration": {"type": "number", "description": "Seconds before auto-dismiss (default 30, max 300)"},
                "source": {"type": "string", "description": "Origin chip label"},
                "screen": {"type": ["string", "number", "null"], "description": "Display id, index, label, 'primary', or 'focused'. Omit for primary."},
                "buttons": BUTTONS_SCHEMA,
                **ANSWER_PROPERTIES,
            },
            "required": ["title"],
        },
        "handler": handle_show_docs,
    },
    "show_html": {
        "name": "show_html",
        "description": (
            "Show the docs card in HTML mode — the explicit 'I need a real layout' tool. "
            "Same card as show_docs, same `buttons`, but the body is an HTML fragment "
            "instead of Markdown. Reach for it when Markdown cannot express the shape: KPI "
            "tiles in a grid, a sprint board, a comparison matrix, inline SVG sparkline or "
            "donut, progress bars, a mini dashboard with five boxes. For prose, a table, a "
            "diff or a mermaid diagram, keep show_docs in markdown — it is shorter and it "
            "renders better at 430px.\n"
            "SANITIZED, always: whitelist of tags (div/span/p/h1-h6/table/ul/ol/li/section/"
            "strong/em/code/pre/blockquote/details/svg primitives/a/img https), whitelist "
            "of CSS properties (no position, no url(), no @import), no script, no iframe, "
            "no form, no event handler, no data-* attribute. A dropped tag is unwrapped, "
            "its text survives.\n"
            "TRIGGER: an <a href=\"elia-subworker-trigger:...\"> is kept by the sanitizer "
            "and triggers the named subworker on click (same grammar as show_docs: agent, "
            "percent-encoded prompt, optional http(s) url). Use the `buttons` parameter for "
            "a louder confirmation.\n"
            "Utility classes provided by the card: .row .between .grid .grid-2 .grid-3 "
            ".card .kpi .kpi-label .pill .pill.ok|.warn|.bad .bar>.bar i .muted .mono "
            ".right .center .small. Inline style is allowed for the rest.\n"
            "ANSWERS: same as show_docs — `answer_file` plus at least one button records the "
            "click, and the call blocks by default until the answer or the card timeout, "
            "returning it in the tool result. `wait_seconds` sets the timeout; 0 returns "
            "immediately. No button: the call returns immediately."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Title of the card"},
                "html": {"type": "string", "description": "Sanitized HTML fragment (no <html>/<body> needed)"},
                "level": {
                    "type": "string",
                    "enum": list(LEVELS),
                    "description": "Accent color: info/success/warning/error",
                },
                "duration": {"type": "number", "description": "Seconds before auto-dismiss (default 30, max 300)"},
                "source": {"type": "string", "description": "Origin chip label"},
                "screen": {"type": ["string", "number", "null"], "description": "Display id, index, label, 'primary', or 'focused'. Omit for primary."},
                "buttons": BUTTONS_SCHEMA,
                **ANSWER_PROPERTIES,
            },
            "required": ["title", "html"],
        },
        "handler": handle_show_html,
    },
    "list_screens": {
        "name": "list_screens",
        "description": "List every connected macOS display, including ids, labels, sizes and which one is focused.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": handle_list_screens,
    },
    "get_focused_screen": {
        "name": "get_focused_screen",
        "description": "Return the display that currently has focus, so a popup can be shown on the right screen.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": handle_get_focused_screen,
    },
    "get_answer": {
        "name": "get_answer",
        "description": (
            "Read the JSON answer a popup wrote to its `answer_file`, or wait for it. Use it "
            "when a show_* call was made with `wait_seconds: 0` (fire-and-forget) and the "
            "answer is needed later, or to recover an answer after a restart. Returns the "
            "answer object (reason 'button' with the clicked label/index/action, or "
            "'dismissed'/'timeout'/'closed') or 'Pending' when nothing was clicked yet. "
            "`wait_seconds` blocks up to 300 s for the click; omit it for a quick check."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {**ANSWER_PROPERTIES},
            "required": ["answer_file"],
        },
        "handler": handle_get_answer,
    },
    "dismiss_all_popups": {
        "name": "dismiss_all_popups",
        "description": "Immediately close every popup currently shown on screen.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": handle_dismiss_all,
    },
}


# ─── MCP Server Loop ────────────────────────────────────────────────────────


def main() -> None:
    mcp_log("macos-popup MCP Server starting...")
    mcp_log(f"daemon endpoint: {BASE} | electron: {ELECTRON_BIN.exists()}")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue

        msg_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params", {})

        if method == "initialize":
            mcp_send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "macos-popup", "version": "2.3.0"},
                    "capabilities": {"tools": {}},
                },
            })

        elif method == "notifications/initialized":
            pass

        elif method == "tools/list":
            tools_list = [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "inputSchema": t["inputSchema"],
                }
                for t in TOOLS.values()
            ]
            mcp_send({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools_list}})

        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments", {})
            tool = TOOLS.get(tool_name)
            if tool:
                try:
                    result = tool["handler"](tool_args)
                    mcp_send({"jsonrpc": "2.0", "id": msg_id, "result": result})
                except Exception as e:
                    mcp_log(f"Error handling {tool_name}: {e}")
                    mcp_send({
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "error": {"code": -32603, "message": f"Internal error: {e}"},
                    })
            else:
                mcp_send({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32601, "message": f"Tool not found: {tool_name}"},
                })

        elif method in ("shutdown", "exit"):
            break

        elif method == "ping":
            mcp_send({"jsonrpc": "2.0", "id": msg_id, "result": {}})

        else:
            mcp_send({
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })


if __name__ == "__main__":
    main()
