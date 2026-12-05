#!/usr/bin/env python3
"""notify.py — send a macOS popup through the macos-popup MCP.

Why this exists: `mcp-cli` takes the tool arguments as one shell string of JSON, so
an apostrophe, a newline or a backtick in the message silently breaks the call.
Here the payload is built in Python and never passes through a shell, so any text
works. Falls back to the daemon's HTTP endpoint when mcp-cli is not on PATH, which
makes the same call usable from cron and from subworker shells.

Usage:
  notify.py notify  --title T [--message M | --message-file F | --message-stdin]
                    [--level info|success|warning|error] [--duration SECS]
                    [--source LABEL] [--screen SPEC]
                    [--button "LABEL|TARGET|STYLE" ...]
                    [--answer-file PATH [--wait SECS]]
  notify.py docs    --title T [--markdown M | --markdown-file F | --markdown-stdin]
                    [--level ...] [--duration SECS] [--source LABEL] [--screen SPEC]
                    [--button "LABEL|TARGET|STYLE" ...]
                    [--answer-file PATH [--wait SECS]]
  notify.py docs    --title T (--html H | --html-file F | --html-stdin)
                    # same card, sanitized HTML instead of Markdown
  notify.py answer  --answer-file PATH [--wait SECS]
                    # read (or wait for) the answer a card wrote
  notify.py screens
  notify.py focused
  notify.py dismiss
  notify.py health

With --answer-file and at least one --button, the show_* call blocks for the card
duration unless --wait is given. No button means no answer to wait for: the call
returns immediately, even with --answer-file.

Exit code 0 only when the daemon accepted the popup.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PORT = int(os.environ.get("POPUP_PORT", "5789"))
BASE = f"http://127.0.0.1:{PORT}"
LEVELS = ("info", "success", "warning", "error")
TOOL_NOTE_PREFIX = "[macos-popup]"
BUTTON_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})[ \t]*buttons[ \t]*$", re.MULTILINE)
ANSWER_GRACE = 2.0
MAX_WAIT = 300.0


def log(msg: str) -> None:
    print(msg, file=sys.stdout, flush=True)


def die(msg: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"error: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(2)


def read_text(path: str | None, inline: str | None, from_stdin: bool, what: str) -> str:
    """Exactly one source of the text, in that order of precedence."""
    if from_stdin:
        return sys.stdin.read()
    if path:
        p = Path(path).expanduser()
        if not p.is_file():
            die(f"--{what}-file not found: {p}")
        return p.read_text(encoding="utf-8")
    return inline or ""


def read_answer(path: str, wait: float = 0.0) -> str | None:
    """Return the answer JSON as text, polling until it exists or `wait` expires."""
    p = Path(path).expanduser()
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        try:
            return json.dumps(json.loads(p.read_text(encoding="utf-8")), ensure_ascii=False, indent=2)
        except (FileNotFoundError, NotADirectoryError):
            pass
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            pass
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.25)


def has_answer_buttons(args: dict, tool: str) -> bool:
    """True when the card carries a real button that can produce an answer.

    Mirrors the server: explicit `buttons` on any card, or a fenced ```buttons
    block in a Markdown docs card. HTML mode has no button element.
    """
    raw = args.get("buttons")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.split("|", 1)[0].strip():
                return True
            if isinstance(item, dict) and str(item.get("label", "")).strip():
                return True
    if tool == "show_docs" and args.get("format") != "html":
        return bool(BUTTON_FENCE_RE.search(str(args.get("markdown") or "")))
    return False


def effective_wait(args: dict, tool: str) -> float:
    """Blocking seconds for a show_* call, or 0 when there is nothing to answer.

    No button -> no wait, even with an answer_file: only dismissal/timeout could
    be written, so the agent should keep working. With a button, the default is
    the card duration (+2 s grace); `wait_seconds: 0` opts out, and a positive
    wait with no `duration` becomes the card duration.
    """
    if not args.get("answer_file") or not has_answer_buttons(args, tool):
        return 0.0
    raw = args.get("wait_seconds")
    wait_given = raw is not None and str(raw).strip() != ""
    try:
        wait_value = float(raw or 0)
    except (TypeError, ValueError):
        wait_value = 0.0
    wait_value = max(0.0, min(wait_value, MAX_WAIT))
    if wait_given and wait_value <= 0:
        return 0.0

    default_duration = 30.0 if tool == "show_docs" else 8.0
    if wait_given and wait_value > 0 and args.get("duration") in (None, ""):
        duration = max(3.0, min(wait_value, MAX_WAIT))
    else:
        try:
            duration = float(args.get("duration") or default_duration)
        except (TypeError, ValueError):
            duration = default_duration
        duration = max(3.0, min(duration, 300.0))
    return min(duration + ANSWER_GRACE, MAX_WAIT)


def find_mcp_cli() -> str | None:
    found = shutil.which("mcp-cli")
    if found:
        return found
    for candidate in (Path.home() / ".local/bin/mcp-cli", Path("/usr/local/bin/mcp-cli")):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def http_json(method: str, path: str, payload: dict | None = None, timeout: float = 25.0) -> dict:
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode() or "{}")


def call_tool(tool: str, args: dict) -> tuple[bool, str]:
    """Call through mcp-cli; on missing binary or transport failure, hit the daemon."""
    forced_http = os.environ.get("POPUP_FORCE_HTTP") == "1"
    cli = None if forced_http else find_mcp_cli()
    if cli:
        try:
            # The wait is spent inside the MCP server, so the CLI timeout must
            # cover it or a long question is killed at 60 s. get_answer uses its
            # explicit wait; show_* uses the same effective wait as the server.
            if tool == "get_answer":
                cli_timeout = 60 + float(args.get("wait_seconds", 0) or 0)
            else:
                cli_timeout = 60 + effective_wait(args, tool)
            proc = subprocess.run(
                [cli, "call", "macos-popup", tool, json.dumps(args, ensure_ascii=False)],
                capture_output=True,
                text=True,
                timeout=cli_timeout,
            )
            # multi-line results (list_screens) must keep every line, only the
            # server's own banner is noise.
            lines = [
                ln.rstrip()
                for ln in (proc.stdout + "\n" + proc.stderr).splitlines()
                if ln.strip() and not ln.strip().startswith(TOOL_NOTE_PREFIX)
            ]
            text = "\n".join(lines)
            failed = any(ln.strip().startswith("Failed") for ln in lines)
            if proc.returncode == 0 and text and not failed:
                return True, text
            if not text:
                text = f"mcp-cli exited {proc.returncode} with no output"
        except (subprocess.TimeoutExpired, OSError) as exc:
            text = f"mcp-cli failed: {exc}"
    else:
        text = "forced HTTP mode" if forced_http else "mcp-cli not found"

    # get_answer has no daemon route: the answer is the file itself.
    if tool == "get_answer":
        answer = read_answer(args["answer_file"], float(args.get("wait_seconds", 0) or 0))
        if answer is None:
            return False, f"No answer at {args['answer_file']} yet"
        return True, answer

    # Fallback: talk to the daemon directly.
    try:
        if tool == "show_popup":
            out = http_json("POST", "/popup", {"mode": "notify", **args})
        elif tool == "show_docs":
            out = http_json("POST", "/popup", {"mode": "docs", **args})
        elif tool == "dismiss_all_popups":
            out = http_json("POST", "/dismiss_all", {})
        elif tool == "list_screens":
            out = http_json("GET", "/screens")
        elif tool == "get_focused_screen":
            out = http_json("GET", "/focused_screen")
        else:
            return False, f"unknown tool {tool}"
    except (urllib.error.URLError, OSError) as exc:
        return False, f"{text}; daemon unreachable on {BASE}: {exc}"

    if out.get("ok"):
        if not tool.startswith("show_"):
            return True, json.dumps(out, ensure_ascii=False)
        text = "Popup displayed on screen."
        wait = effective_wait(args, tool)
        if args.get("answer_file") and wait > 0:
            answer = read_answer(args["answer_file"], wait)
            text += "\n" + (f"Answer received:\n{answer}" if answer else f"No answer after {wait:g}s")
        return True, text
    return False, f"{text}; daemon said: {out.get('error')}"


def payload(args: argparse.Namespace, mode: str) -> dict:
    level = (args.level or "info").lower()
    if level not in LEVELS:
        die(f"--level must be one of {', '.join(LEVELS)} (got {args.level!r})")

    data: dict = {"level": level, "source": args.source}
    if args.duration is not None:
        if not 3 <= args.duration <= 300:
            die("--duration must be between 3 and 300 seconds (the daemon clamps it anyway)")
        data["duration"] = args.duration
    if args.screen:
        data["screen"] = args.screen
    if args.button:
        data["buttons"] = list(args.button)
    if args.answer_file:
        if not (os.path.isabs(os.path.expanduser(args.answer_file))):
            die("--answer-file must be an absolute path or start with ~/")
        data["answer_file"] = os.path.abspath(os.path.expanduser(args.answer_file))
        if args.wait is not None:
            if args.wait < 0:
                die("--wait must be positive")
            data["wait_seconds"] = min(float(args.wait), 300.0)
    elif args.wait is not None:
        die("--wait requires --answer-file")

    title = (args.title or "").strip()
    if not title:
        die("--title is required: it is the bold line Wael reads first")
    data["title"] = title

    if mode == "notify":
        message = read_text(args.message_file, args.message, args.message_stdin, "message").strip()
        if not message and not title:
            die("nothing to show")
        data["message"] = message
    else:
        as_html = bool(args.html_file or args.html_stdin or (args.html or "").strip())
        if as_html:
            body = read_text(args.html_file, args.html, args.html_stdin, "html")
            data["format"] = "html"
        else:
            body = read_text(args.markdown_file, args.markdown, args.markdown_stdin, "markdown")
        if not body.strip():
            die("nothing to show: pass --markdown/--markdown-file or --html/--html-file")
        data["markdown"] = body
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a macOS popup via the macos-popup MCP.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name in ("notify", "docs"):
        p = sub.add_parser(name)
        p.add_argument("--title", required=True)
        p.add_argument("--level", default="info", choices=list(LEVELS))
        p.add_argument("--duration", type=int)
        p.add_argument("--source", default="Elia")
        p.add_argument("--screen")
        p.add_argument("--answer-file", help="absolute JSON path that receives the clicked button")
        p.add_argument("--button", action="append", default=[], metavar="LABEL|TARGET|STYLE",
                       help="repeatable action button; TARGET is https://, copy:..., elia-subworker-trigger:..., or dismiss (default). STYLE is primary/secondary/danger")
        p.add_argument("--wait", type=float, default=None,
                       help="card lifetime / wait target in seconds (min 3, call waits +2s grace); omit to use duration; 0 returns immediately (requires --answer-file)")
        if name == "notify":
            p.add_argument("--message", default="")
            p.add_argument("--message-file")
            p.add_argument("--message-stdin", action="store_true")
        else:
            p.add_argument("--markdown", default="")
            p.add_argument("--markdown-file")
            p.add_argument("--markdown-stdin", action="store_true")
            p.add_argument("--html", default="", help="HTML fragment, rendered sanitized")
            p.add_argument("--html-file")
            p.add_argument("--html-stdin", action="store_true")

    answer = sub.add_parser("answer", help="read the answer a card wrote")
    answer.add_argument("--answer-file", required=True)
    answer.add_argument("--wait", type=float, default=0.0,
                        help="block up to N seconds for the answer")

    for name in ("screens", "focused", "dismiss", "health"):
        sub.add_parser(name)

    args = parser.parse_args()

    if args.cmd == "notify":
        ok, text = call_tool("show_popup", payload(args, "notify"))
    elif args.cmd == "docs":
        ok, text = call_tool("show_docs", payload(args, "docs"))
    elif args.cmd == "answer":
        if not os.path.isabs(os.path.expanduser(args.answer_file)):
            die("--answer-file must be an absolute path or start with ~/")
        if args.wait < 0:
            die("--wait must be positive")
        ok, text = call_tool("get_answer", {
            "answer_file": os.path.abspath(os.path.expanduser(args.answer_file)),
            "wait_seconds": min(float(args.wait), 300.0),
        })
    elif args.cmd == "screens":
        ok, text = call_tool("list_screens", {})
    elif args.cmd == "focused":
        ok, text = call_tool("get_focused_screen", {})
    elif args.cmd == "dismiss":
        ok, text = call_tool("dismiss_all_popups", {})
    else:  # health
        try:
            text = json.dumps(http_json("GET", "/health", timeout=3.0), ensure_ascii=False)
            ok = True
        except (urllib.error.URLError, OSError) as exc:
            ok, text = False, f"daemon down on {BASE}: {exc}"

    log(text)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
