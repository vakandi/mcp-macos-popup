# macos-popup — full surface and internals

Read this when the SKILL.md summary is not enough: a parameter is missing, a popup
misbehaves, or the daemon has to be inspected directly.

## Where the pieces live

- MCP server: `/Users/vakandi/Documents/mcps_server/electron-macos-popup/server.py`
  (registered in `/Users/vakandi/.config/mcp/mcp_servers.json` as `macos-popup`,
  launched by `python3`, stdio JSON-RPC).
- Daemon: `main.js` in the same folder, Electron process, HTTP on `127.0.0.1:5789`.
- Renderer: `popup.html` (self-contained: CSS, the Markdown renderer, syntax highlighting,
  the HTML sanitizer and the HTML utility classes).
- Daemon binary: `node_modules/.bin/electron`. The server spawns it with
  `start_new_session` and waits up to 20 s for `/health` to answer.

Port override: set `POPUP_PORT` in the environment of **both** the MCP server and any
direct HTTP call; the default is 5789.

Sound: the MCP server plays a chime for every card after the daemon confirms it.
`POPUP_SOUND` is `on` by default — set `off` (`0`, `false`, `no`, `none`, `disabled`,
`mute` also work) to silence it. `POPUP_SOUND_FILE` points at any `afplay`-readable file,
`~` expanded; the default is the bundled `sound/default.wav`. `afplay` runs detached, so
the sound never delays a call — including the blocking `answer_file` wait.

## show_popup

- `title` — required, short, bold line.
- `message` — plain text only, rendered with `pre-wrap` (line breaks survive, but
  `**bold**` and backticks appear literally). No Markdown.
- The **title** of both cards is one line with ellipsis (`nowrap`): past ~40
  characters the end is replaced by `…`, and the full text is only in the tooltip.
- Clicking a `show_popup` card dismisses it immediately (links and buttons are excluded). A
  `show_docs` card has an explicit close button instead.
- `level` — `info` (blue) | `success` (green) | `warning` (orange) | `error` (red).
  An unknown value is silently coerced to `info` by both the server and the daemon.
- `duration` — seconds, default 8, clamped to 3–300.
- `source` — chip label, default `Elia`.
- `screen` — display id / index / label / `primary` / `focused`; default primary.
- `answer_file` — absolute JSON path (or `~/...`). Pair it with at least one real button.
  The daemon clears it when the card appears, then writes it atomically exactly once: the
  clicked button, or `reason: dismissed / timeout / closed`. Without a button the call
  returns immediately and only a dismissal/timeout can ever be written. Use a fresh path
  per question.
- `wait_seconds` — requires `answer_file` **and at least one real button**. With a button,
  the call blocks by default: omit it and the wait follows `duration` (+2 s grace). A
  positive value sets the card's lifetime only when `duration` is omitted; with `duration`
  present, `duration` wins and the wait is `duration` + 2 s. `0` returns immediately.
  Without a button the call always returns immediately. Max 300.

Card width 380 px. Long messages are clipped by the card, so the conclusion belongs
in the first sentence.

## show_docs

Same parameters except `markdown` replaces `message`, and `duration` defaults to 30.
Card width 480 px. Body scrolls when the content exceeds the window.

`format` — `"markdown"` (default) or `"html"`. In `html` mode the body is sanitized
instead of parsed as Markdown; `html` can carry the fragment instead of `markdown`
(equivalent, clearer at the call site). An explicit `format: "markdown"` wins over the
presence of `html`. Body is capped at 400 000 characters in both modes.

`show_html` is the same card with `format` forced to `html` — same `title`, `level`,
`duration`, `source`, `screen`, `buttons`. Prefer it when the intent is a layout: the
choice is then visible in the call, not buried in a parameter.

Rendered Markdown: ATX and setext headings, paragraphs, nested and ordered lists,
task lists, tables with alignment, blockquotes (nested, `>`/`>>`/`>>>`), fenced code
with a language label and token highlighting, `diff` colouring, indented code, inline
code (1/2/3 backtick runs), images, links, autolinks, bold, italic, strike, mark,
horizontal rules, backslash escapes.

Diagrams: a fence tagged `mermaid` (or `mmd`, `flowchart`, `graph`, `sequence`, `gantt`,
`pie`, `classdiagram`, `statediagram`, `er`, `journey`) is rendered to SVG by the bundled
mermaid 10.9.5, `theme: dark`, `securityLevel: strict`. The bundle is lazy-loaded on the
first diagram of a card. Invalid syntax keeps the source visible in a red-bordered block
labelled “diagram invalide — source affichée”; a missing `node_modules/mermaid` degrades to
the plain code block. `preload.js` never executes it — the renderer does.

Not rendered: raw HTML blocks (escaped on purpose), footnotes, definition lists,
reference-style links, mermaid `%%{init}%%` directives. Do not rely on them.

## HTML mode (show_html / format:"html")

The fragment is **never injected as-is**. `DOMParser` builds an inert document (no script
runs, no image loads, no form posts), then a whitelist rebuilds the tree node by node.

- kept tags: `div span p section article header footer h1-h6 hr br ul ol li dl dt dd table
  thead tbody tfoot tr th td caption strong b em i u s del ins mark small code pre kbd sub
  sup blockquote figure figcaption details summary a img abbr time` plus SVG primitives
  `svg g path rect circle ellipse line polyline polygon text tspan`
- dropped with subtree: `script style iframe frame object embed applet link meta base form
  input button textarea select option video audio source canvas map area noscript template
  slot math foreignObject animate set use image symbol pattern mask filter`
- unknown tag → **unwrapped** (children kept, tag dropped)
- attributes: `class`, `style` (property whitelist, no `url(`/`expression(`/`@import`),
  `colspan rowspan align valign width height`, SVG geometry/paint attributes
- `id` and `data-*` are dropped — a payload can never shadow the card's own `#title`/`#body`
- `a` → `href` only `http(s)`/`mailto`, forced `target=_blank rel="noreferrer noopener"`
- `img` → only `https:` or `data:image/(png|jpeg|gif|webp);base64`; an img with no accepted
  src is removed rather than rendered as a broken glyph
- `on*` never survives anywhere

Utility classes provided by the renderer: `.row` `.between` `.grid` `.grid-2` `.grid-3`
`.card` `.kpi` `.kpi-label` `.pill` (+`.ok .warn .bad`) `.bar>i` (+`.ok .warn .bad`)
`.muted` `.mono` `.small` `.right` `.center`. Tables, `pre`, `blockquote` and
`details/summary` inherit the Markdown styling. Recipes: `html-cookbook.md`.

## buttons (both cards)

**Rule: when the card asks Wael to act and the action has a URL, pass `buttons`.** The
button opens his default browser — the logged-in session — in one click, which a link in a
paragraph never guarantees.

- object form: `{"label":"Open the result","url":"https://…"}` → default browser;
  `{"label":"Copy the SHA","copy":"682082f"}` → clipboard; `{"label":"Close"}` → dismiss;
  `style` = `primary` | `secondary` | `danger`.
- string form: `"Label | https://… | primary"` (`copy:value`, `dismiss` for the others).
- `show_docs` also renders a fenced `buttons` block in place, one button per line, same
  grammar.
- Caps enforced by the server and the daemon: 4 buttons, label 60 chars, `copy` 2000 chars.
  A URL that is not `http(s)` is dropped — a payload built by a model can never reach
  another protocol handler.
- Rendering: `.btn` row under the body, first button primary and tinted with the card level,
  a copy flashes `✓` for 1.2 s, a dismiss closes the card.
- Without `answer_file` a button returns nothing to the agent. With one, every click (and
  dismiss/timeout/close) is written to that JSON file; `wait_seconds` or `get_answer`
  returns it. `answer_file` alone, with no button, produces no answer and does not block.
  See **Answers** below.

## Answers (answer_file / wait_seconds)

The daemon clears `answer_file` when the card is created, then writes it **once** on the
first resolution: a button click, `dismissed`, `timeout`, or `closed`. The write happens
before the action runs (browser, clipboard, trigger), so a slow action cannot swallow it.
The file is mode 0600; the parent directory is created.

Payload:

```json
{"version":1,"id":3,"title":"Deploy v1.4.2?","mode":"notify","source":"Elia","screen":1,
 "reason":"button","answered_at":"2026-12-05T17:42:11.310Z",
 "button":{"index":0,"label":"Ship","action":"dismiss","value":"yes","trigger":null,"style":"primary"},
 "answer_file":"/tmp/answer-deploy.json"}
```

- `reason` — `button`, `dismissed`, `timeout`, `closed`.
- `button` — `null` unless `reason` is `button`; then `index` (0-based), `label` (60 chars
  max), `action` (`open` / `copy` / `dismiss` / `trigger`), `value` (URL, copied text, or the
  plain `value` you set on the button), `trigger` (`{agent,prompt,url}` or `null`), `style`.
- Only real `buttons` are recorded. An `<a href>` inside an HTML body is navigation, not an
  answer.
- Dismiss/timeout/close mean **no button was chosen** — never read them as consent.

Reads:

- **Default** — `show_popup` / `show_docs` / `show_html` with `answer_file` **and at least
  one button** block until the card resolves, then append the parsed answer to the tool
  result. The wait is the card's `duration` (+2 s grace), so the card timeout is the call
  timeout. One call, no polling.
- **No button** — the call returns immediately, even with `answer_file`; nothing but a
  dismissal or timeout could be written, so the agent keeps working.
- `wait_seconds` positive — sets the timeout. With no `duration`, it also sets the card's
  lifetime, so `wait_seconds: 120` gives a 120 s question. With an explicit `duration`, the
  card wins; the call waits for it. An explicit positive value never returns before the
  card can time out.
- `wait_seconds: 0` — explicit fire-and-forget: return immediately with the answer path.
- `get_answer` — `{"answer_file": "...", "wait_seconds": 0}` returns the existing answer or
  says it is missing; a positive `wait_seconds` polls up to 300 s.

`answer_file` must be absolute or start with `~/`; `wait_seconds` without it is an error.
`duration` is clamped to 3–300 by the daemon; the server uses the same clamp to compute the
blocking wait. Only a real button (`buttons` parameter, or a fenced `buttons` block in a
Markdown docs card) counts; an `<a href>` in an HTML body does not.

## list_screens

Returns one line per display with `id`, `label`, `primary`/`focused` markers and the
work-area size, plus the focused screen id. On the current machine:

```
- 1: Built-in Retina Display (primary, focused) — 1512x891
Focused screen id: 1
```

## get_focused_screen

Returns the display holding the focused window, falling back to the display under
the cursor. `id`, `label`, `workArea`, `primary`.

The daemon hides the Electron window from the focus chain (`showInactive`,
`skipTaskbar`, dock hidden), so its own popups do not steal focus and do not change
which display counts as focused.

## dismiss_all_popups

Closes every open card with the 260 ms fade. Useful before a batch of test cards; no
longer required before a fresh report — the stack opens a second column instead of
pushing the new card off-screen.

## Geometry, caps and stacking

- Position: right edge minus 16 px margin, top margin 16 px, per display.
- Cards fill the **right column** top to bottom with a 12 px gap; a card that would cross
  the bottom edge opens a **second column on its left** (stride 492 px), two columns max.
- Closing a card re-packs the stack from scratch, oldest first: the left column slides
  back into the place the right one freed, so no hole stays on screen.
- Window height follows the measured content, clamped to `[90, 72 % of work-area height]`.
- Past that clamp the body scrolls; the card gets `.scrollable` when it detects the cap.
- `alwaysOnTop` at the `floating` level, frameless, transparent, `under-window`
  vibrancy, dark theme forced.

## Failure modes seen in practice

- `Popup displayed on screen.` is emitted when the daemon answered `ok` — it proves
  the window was created, not that anyone read it. Never escalate that to "notified".
- First call in a session can take up to 20 s (Electron cold start). A retry loop
  spawns a second Electron that exits on `EADDRINUSE`, so wait instead of hammering.
- `Electron binary not found` → `npm install` inside the daemon project.
- Daemon alive but nothing visible → wrong display; use `screen: "focused"`, and
  check `/health` `popups` count to confirm a window is actually open.
- `mcp-cli` absent or broken → the same daemon accepts plain HTTP:
  `curl -s -X POST http://127.0.0.1:5789/popup -H 'Content-Type: application/json' -d '{"mode":"notify","title":"x"}'`
  and `curl -s http://127.0.0.1:5789/health`. `scripts/notify.py` does this switch
  by itself; `POPUP_FORCE_HTTP=1` forces it to prove which half is broken.

## Privacy rule, restated because it is the one that bites

The card is rendered on a physical display that a client, a screen share or a camera
may see. Titles, messages and Markdown must be free of tokens, credentials, keys,
client PII and anything not already safe in the chat. When the useful text contains
one of those, describe it and point to the file.
