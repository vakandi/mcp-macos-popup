# mcp-macos-popup

MCP server for native macOS popup notifications, with multi-screen support.

It shows dark glassy popup cards on macOS and lets an AI agent target a specific display. On multi-monitor setups, it can list every screen and return the screen that currently has focus.

## Tools

- `show_popup` — quick notification popup
- `show_docs` — larger Markdown popup
- `show_html` — same card, sanitized HTML body (dashboards, KPI tiles, badges, SVG)
- `get_answer` — read the JSON answer a card wrote to its `answer_file`
- `dismiss_all_popups` — close all popups
- `list_screens` — list connected displays
- `get_focused_screen` — return the focused display

All card tools accept an optional `screen` argument: display id, index, label, `primary`, or `focused`.

## Markdown surface (`show_docs`)

The docs card renders more than a notification has any right to:

- headings (ATX and setext), horizontal rules, hard breaks, escapes
- nested / ordered / task lists
- tables with per-column alignment, inline code and bold inside cells
- blockquotes, nested — `>`, `>>`, `>>>` render as indented rails
- fenced code with a language label and token highlighting for
  js/ts/py/rs/go/sh/sql/java/swift/c/cpp/csharp/php/rb/json/yaml/toml/ini/html/css/md,
  plus `diff` colouring
- inline code spans with one, two or three backticks
- **mermaid diagrams**: a ` ```mermaid ` fence is rendered to SVG (flowchart, sequence,
  state, ER, gantt, pie, class). Mermaid is lazy-loaded, dark-themed and sandboxed with
  `securityLevel: strict`; invalid syntax keeps the source visible in a red-bordered block
- a ` ```buttons ` fence renders real action buttons, one per line: `Label | target | style`
  where `target` is an `https://` URL, `copy:value`, or an
  `elia-subworker-trigger:<agent>?prompt=…` href that triggers a subworker on click

A trigger target does not open a browser: the daemon calls EliaTopBar on
`127.0.0.1:5790`, which routes the prompt to `devin acp` or the Bun bridge following the
agent config (fallback: Bun `:5656` directly). The prompt is percent-encoded; the button
animates, then shows `✓` or `✗`. The same scheme works in a Markdown link, an HTML
`<a href>`, and a `buttons` entry (`{"trigger":{"agent":…,"prompt":…}}`).

Raw HTML is escaped in Markdown mode, not rendered.

## HTML mode (`show_html`, or `show_docs` with `format:"html"`)

Same 480 px card, but the body is a sanitized HTML fragment — the mode for KPI tiles,
status badges, event lists, job boards and anything that has to be *seen* rather than
read. A 480 px card holds a four-tile row, a dated list, coloured state pills and an alert
row, legible at a glance with no scrolling.

Sanitized, never injected as-is: `DOMParser` parses into an inert document, then a
whitelist rebuilds the tree.

- dropped with subtree: `script`, `style`, `iframe`, `object`, `embed`, `form`, `input`,
  `button`, `textarea`, `select`, `video`, `canvas`, `link`, `meta`, `foreignObject`
- unknown tags are unwrapped; `on*` handlers never survive
- `id` and `data-*` are dropped; `class` survives
- `href` only `http(s)`/`mailto`; `img` only `https:` or `data:image/(png|jpeg|gif|webp)`
- `style` keeps a property whitelist and rejects `url()`, `@import`, `expression()`
- SVG primitives (`path`, `rect`, `circle`, `polyline`, `text`…) are allowed, no scriptable
  SVG element

Utility classes shipped by the renderer: `.row` `.between` `.grid` `.grid-2` `.grid-3`
`.card` `.kpi` `.kpi-label` `.pill` (`.ok` `.warn` `.bad`) `.bar>i` `.muted` `.mono`
`.small` `.right` `.center`.

```bash
mcp-cli call macos-popup show_html '{"title":"Build","html":"<div class=\"row between\"><span class=\"kpi\">16</span><span class=\"pill ok\">5 passed</span></div>"}'
```

## Answers (`answer_file`)

A card can ask a question: pass `answer_file` (absolute path or `~/...`) **and at least one
real button**. The daemon clears that file when the card appears, then writes it
**atomically exactly once** — the clicked button, or `reason: dismissed / timeout /
closed`. With a button, the `show_*` call blocks by default and returns the answer in its
result: one call, no polling. The wait follows the card's `duration`; `wait_seconds` sets
the card's lifetime only when `duration` is omitted. With both, `duration` wins and the wait
is `duration + 2 s`. Pass `wait_seconds: 0` for fire-and-forget, or read it later with
`get_answer`.

Without a button there is nothing to answer: the call returns immediately even if
`answer_file` was passed, so the agent keeps working instead of waiting for a dismissal or
timeout.

```bash
mcp-cli call macos-popup show_docs '{"title":"Deploy v1.4.2?","markdown":"Staging is green.","answer_file":"/tmp/answer-deploy.json","wait_seconds":120,"buttons":[{"label":"Ship","action":"dismiss","value":"yes","style":"primary"},{"label":"Not yet","action":"dismiss","value":"no"}]}'
mcp-cli call macos-popup get_answer '{"answer_file":"/tmp/answer-deploy.json","wait_seconds":30}'
```

The file carries `reason` (`button`, `dismissed`, `timeout`, `closed`), `answered_at`, and
`button` = `{index, label, action, value, trigger, style}` or `null`. Only real `buttons`
are recorded; an `<a href>` link is navigation, not an answer. Use a fresh path per
question — dismiss, timeout and close mean no button was chosen.

The blocking default is the point: with a button and no `wait_seconds`, the call waits for
`duration + 2 s`, so a question card cannot turn into a shell-polling loop. A positive
`wait_seconds` with no `duration` becomes the card's duration, so `wait_seconds: 120` gives
a 120 s question. With `duration` present, `duration` wins and the call never outlives the
card. No button means no wait, whatever `wait_seconds` says.

## Sound

Every card is announced by a short chime, played the moment the daemon confirms the card is
on screen. It is fire-and-forget (`afplay`, own process): the tool call never waits on it,
and the answer/wait path is unchanged.

- `POPUP_SOUND` — `on` (default) or `off`. `0`, `false`, `no`, `none`, `disabled`, `mute`
  also silence it.
- `POPUP_SOUND_FILE` — path to any audio file `afplay` understands. Default:
  `sound/default.wav`, bundled. `~` is expanded.

Set them in the MCP server entry, not in the shell that spawns the client:

```json
{
  "mcpServers": {
    "macos-popup": {
      "command": "mcp-macos-popup",
      "env": {
        "POPUP_SOUND": "on",
        "POPUP_SOUND_FILE": "~/Sounds/notification.aiff"
      }
    }
  }
}
```

Sound plays only for cards (`show_popup`, `show_docs`, `show_html`), never for
`dismiss_all_popups`, `list_screens` or `get_answer`.

## Card layout

Cards fill the right edge top to bottom; a card that would cross the bottom of the work
area opens a second column on its left. Two columns maximum, and closing a card re-packs
the stack so the left column slides back into the freed place.


## Install

```bash
npm install -g mcp-macos-popup
```

Or run directly:

```bash
npx mcp-macos-popup
```

Electron is installed automatically as a dependency.

## MCP configuration

```json
{
  "mcpServers": {
    "macos-popup": {
      "command": "mcp-macos-popup"
    }
  }
}
```

## Usage

```bash
mcp-cli call macos-popup show_popup '{"title":"Deploy","message":"v1.4.2 is live","level":"info","duration":10}'
mcp-cli call macos-popup list_screens '{}'
mcp-cli call macos-popup get_focused_screen '{}'
```

## Multi-screen

If four displays are connected, call `list_screens` or `get_focused_screen` first, then pass the chosen display id as `screen`:

```bash
mcp-cli call macos-popup show_popup '{"title":"Build","message":"hello","screen":"focused"}'
```

## Development

```bash
npm install
npm run daemon
```

## Download the skill

The agent-facing skill is published in this repo, so it can be used without the npm
package:

- folder — https://github.com/vakandi/mcp-macos-popup/tree/main/skill/macos-popup
- single file — https://raw.githubusercontent.com/vakandi/mcp-macos-popup/main/skill/macos-popup/SKILL.md
- archive — https://github.com/vakandi/mcp-macos-popup/archive/refs/tags/v2.3.0.tar.gz

It explains when to fire a card, how to choose Markdown vs HTML, the 480 px layout budget,
the utility classes, and four copy-paste recipes. `references/html-cookbook.md` is the HTML
cookbook; `references/markdown-cookbook.md` covers the Markdown cards.

Install it for OpenCode:

```bash
# from this checkout
cp -R skill/macos-popup ~/.opencode/skills/macos-popup

# or from the npm package
npm install -g mcp-macos-popup
cp -R "$(npm root -g)/mcp-macos-popup/skill/macos-popup" ~/.opencode/skills/macos-popup
```

Use `~/.config/opencode/skills/macos-popup` instead if your OpenCode install keeps global
skills there.

`scripts/notify.py` takes the text as a file or on stdin, so apostrophes and newlines never
reach a shell, and it falls back to the daemon's HTTP endpoint when `mcp-cli` is absent —
which makes it usable from cron and from subworker shells.
