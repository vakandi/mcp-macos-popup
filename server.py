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


def _deliver(path: str, payload: dict) -> dict:
    try:
        _ensure_daemon()
        return _http("POST", path, payload)
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ─── Tool handlers ──────────────────────────────────────────────────────────


def handle_show_popup(args: dict[str, Any]) -> dict:
    title = str(args.get("title", "")).strip()
    message = str(args.get("message", ""))
    level = args.get("level", "info")
    duration = args.get("duration", 8)
    source = str(args.get("source", "Elia"))
    screen = args.get("screen")

    if not title and not message:
        return {"content": [{"type": "text", "text": "Error: title or message required"}], "isError": True}
    if level not in LEVELS:
        level = "info"

    result = _deliver("/popup", {
        "mode": "notify",
        "title": title or "Notification",
        "message": message,
        "level": level,
        "duration": duration,
        "source": source,
        "screen": screen,
        "buttons": _buttons(args),
    })
    text = "Popup displayed on screen." if result.get("ok") else f"Failed: {result.get('error')}"
    return {"content": [{"type": "text", "text": text}], "isError": not result.get("ok", False)}


def handle_show_docs(args: dict[str, Any]) -> dict:
    title = str(args.get("title", "")).strip()
    fmt, body, fmt_error = _doc_payload(args)
    if fmt_error:
        return {"content": [{"type": "text", "text": fmt_error}], "isError": True}
    level = args.get("level", "info")
    duration = args.get("duration", 30)
    source = str(args.get("source", "Elia"))
    screen = args.get("screen")

    if not title and not body:
        return {"content": [{"type": "text", "text": "Error: title or content required"}], "isError": True}
    if level not in LEVELS:
        level = "info"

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
    })
    kind = "HTML" if fmt == "html" else "Docs"
    text = f"{kind} popup displayed on screen." if result.get("ok") else f"Failed: {result.get('error')}"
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
            "inside the text or a markdown report, use show_docs."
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
            "prompt (spaces %20, `+` %2B, `)` %29 in Markdown links)."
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
            ".right .center .small. Inline style is allowed for the rest."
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
                    "serverInfo": {"name": "macos-popup", "version": "1.1.0"},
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
