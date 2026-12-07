---
name: macos-popup
description: >-
  Show a native macOS popup on Wael's screen through the macos-popup MCP — a short notification card (show_popup), a Markdown report (show_docs), or a sanitized HTML dashboard (show_html) for KPI tiles, badges, event lists and status boards — and manage what is on screen (list_screens, get_focused_screen, dismiss_all_popups). Use this whenever a task finishes, a long build or deploy lands, a job needs to surface a result, an error needs eyes now, a report should be readable without hunting the chat, or a popup must be aimed at a specific monitor. Trigger on "notify me", "popup", "affiche un popup", "mets un popup", "préviens-moi quand c'est fini", "montre-moi le rapport à l'écran", "affiche ça", "ping me when done", or any moment the result matters more on his display than in the transcript — even when he never names the skill or the MCP. Cards can carry `elia-subworker-trigger:` links and buttons that send a prompt to a named subworker on click (Devin or opencode, following the agent config), so Wael confirms the next action without typing in the chat. A card can also carry an `answer_file` plus buttons: the clicked button (or dismissal/timeout) is written as JSON, and with at least one button the `show_*` call blocks by default until it is answered or the card times out, returning the click to the agent — the one-call pattern for asking a question, offering choices, or requesting permission. Without a button the call returns immediately so the agent keeps working; `get_answer` reads the file later if the card was shown with `wait_seconds: 0`. Also use it when it is loaded alongside another skill with no explicit request: that is the signal to keep the user informed on screen as that run progresses.
compatibility: mcp-cli with the macos-popup server registered (already set up at /Users/vakandi/.config/mcp/mcp_servers.json); python3 for the helper script; no network, no credentials.
---

# macOS popup

A popup is the only channel that reaches Wael when he is **not reading the chat** — while a
build runs, while he is on another app, while an agent works unattended. That is the whole
value: the message arrives on a physical screen, unasked, without him scrolling anything.

The message is rendered by a local Electron daemon (`main.js`, port `5789`) that the MCP
server starts on first use. Nothing leaves the machine.

## Before writing a single word — the screen is public

The card lands on a real display that other people can see: a client in the room, a
screen-share, a recording. So a popup carries **no secret, ever**:

- no token, API key, password, cookie, connection string, `.env` line
- no client PII, no ID number, no address, no card digits
- no private detail that is not already safe in a chat

If the useful message contains one of those, cut it out and use a reference instead
("key minted — see `checker/hits.json`"). A popup that leaks is worse than no popup.

## The seven calls

```bash
mcp-cli call macos-popup show_popup '{"title":"Deploy","message":"elia.run live on app-v0.9.4","level":"success","source":"Deploy","duration":8}'
mcp-cli call macos-popup show_docs  '{"title":"Health report","markdown":"## 3 containers\n- api **up**\n- db **up**","level":"info","source":"Ops","duration":45}'
mcp-cli call macos-popup show_html  '{"title":"Build · 30 nov","html":"<div class=\"row between\"><span class=\"kpi\">16</span><span class=\"pill ok\">5 passed</span></div>","level":"info","source":"CI","duration":60}'
mcp-cli call macos-popup get_answer '{"answer_file":"/tmp/popup-answer.json","wait_seconds":0}'
mcp-cli call macos-popup list_screens '{}'
mcp-cli call macos-popup get_focused_screen '{}'
mcp-cli call macos-popup dismiss_all_popups '{}'
```

That syntax is the whole interface. `mcp-cli` first echoes the server's own stderr
banner (`[macos-popup] daemon endpoint: …`); the real answer is what follows it —
`Popup displayed on screen.`, a block of screens, or `Failed: …`.

## Choose the right card

`show_popup` — dark glassy card, 380 px, top-right, stacks downward, auto-dismiss.
One fact, one decision, one status. Title short and concrete ("Deploy", "Build blocked"),
message one sentence in plain text. If you need a bullet list or a code block, you
picked the wrong tool.

`show_docs` — 480 px, taller, scrollable, renders Markdown. For a report, a diff
summary, key findings, a payload dump, a changelog. It stays up ~30 s by default
because it is meant to be *read*, not glimpsed. It carries a close button; a
`show_popup` card is dismissed by clicking anywhere on it (except a link or a button).

`show_html` — the same 480 px card, but the body is a sanitized HTML fragment instead of
Markdown. This is the default for anything that has to be *seen* rather than *read*:
counters, statuses, badges, a "what happened today" list, a status board. Markdown cannot
draw four tiles in a row; HTML can. See **HTML mode** below for the layout budget and the
utility classes.

The distinction matters because of how each card renders: `show_popup` sets the message
as **plain text** (`pre-wrap`, so line breaks survive but `**bold**` and backticks show
literally) and grows until the 72 % cap; `show_docs` parses Markdown and scrolls. A
report squeezed into a notify card renders as noise, and the title of either card is a
single ellipsised line — keep it under ~40 characters or the end disappears.

## Buttons — if Wael must act, the card carries the action

**Every time the popup exists so that Wael does something, and that something can be
expressed as a URL, the card MUST carry a button with that URL.** Not a bare link buried in
a paragraph, not an instruction he has to translate into a click ("open the pull request")
— the button *is* the action, one click, in his real default browser where the sessions are
already logged in.

The test is one question: **can the thing I want him to do be expressed as a URL?**
Yes → button, always. Open an order thread, a dashboard, a PR, a repo, a report, a tracking
page, a local page served over http — all of them become buttons.

```json
{"title":"Build #412 — failed","markdown":"…","buttons":[
  {"label":"Open the log","url":"https://github.com/org/repo/actions/runs/412","style":"primary"},
  {"label":"Copy the SHA","copy":"682082f"},
  {"label":"Close"}
]}
```

Or inline in the Markdown, one button per line inside a `buttons` fence:

````
```buttons
Open the log | https://github.com/org/repo/actions/runs/412 | primary
Copy the SHA | copy:682082f
Close
```
````

Line grammar: `Label | target | style`. `target` is `https://…` (opens the default
browser), `copy:<value>` (clipboard), `elia-subworker-trigger:…` (triggers an agent — see
below), or empty/`dismiss` (closes the card). `style` is `primary` (the default on the
first button), `secondary` or `danger`. Max 4 buttons, label ≤ 60 chars; any other scheme
is dropped by both the server and the daemon.

By default a button sends nothing back to the agent: it opens a page or copies text. Add an
`answer_file` (see **Answers** below) to record the click as JSON instead. A **trigger**
button is the other exception — it *is* the confirmation, and it sends a prompt to a named
agent. That is how Wael says `go` with one click instead of typing it in the chat.

## Trigger an agent from the card — `elia-subworker-trigger:`

A link or a button whose target starts with `elia-subworker-trigger:` does not open a
browser. On click it sends a prompt to a named subworker through **EliaTopBar** (local
endpoint `127.0.0.1:5790`), which routes the run exactly like the menu: `devin acp` when a
Devin model is configured, the Bun bridge (`:5656`) otherwise. If EliaTopBar is not running,
the daemon falls back to the Bun bridge directly.

Grammar:

```
elia-subworker-trigger:<agent>?prompt=<percent-encoded>&url=<optional http(s)>
```

- `<agent>` — the name of a registered local agent (`release-manager`, `build-fixer`, …),
  checked against `^[a-z0-9][a-z0-9_-]{0,63}$`.
- `prompt` — sent verbatim to the agent. Percent-encode it. Spaces can stay as `%20`;
  `+` must be `%2B` (it decodes to a space), and `)` must be `%29` inside a Markdown link.
  Max 16 000 chars.
- `url` — optional `http(s)` URL opened in the default browser **after** the trigger is
  accepted. Use it when the confirmation should also land him on the result.
- `agent` can also be given as a query parameter: `elia-subworker-trigger:?agent=…&prompt=…`.

Three ways to write it:

```markdown
[Confirm the deploy](elia-subworker-trigger:release-manager?prompt=Confirm%20the%20deploy%20of%20v1.4.2)
```

```html
<a href="elia-subworker-trigger:build-fixer?prompt=Inspect%20the%20failing%20build">Run the fixer</a>
```

```buttons
Confirm | elia-subworker-trigger:release-manager?prompt=... | primary
Open the result | https://... | secondary
Close
```

Or structured, without encoding the prompt yourself:

```json
{"label":"Confirm","trigger":{"agent":"release-manager","prompt":"Confirm the deploy of v1.4.2, then run steps 1-3."},"style":"primary"}
```

What happens on click: the button (or link) shows a spinner, then `✓ <route>` when the
trigger is accepted, or `✗ <reason>` when it fails. The card stays one-way — the agent's
answer arrives in its own run, not in the popup. Write the prompt as a complete,
self-contained instruction: the agent receives exactly that text, with no chat context.

Use it for **next-action confirmations**: a release ready to publish, a deploy to approve,
a file to send, a run to relaunch. Never use it to trigger something that itself needs
another confirmation — the click is the confirmation.

## Answers — ask a question and read the click

A normal card is one-way. When the agent actually needs an answer — a choice between
options, a yes/no, a permission — pass `answer_file` **and at least one real button**. The
daemon clears that path when the card appears, then writes it **atomically, exactly once**:
the clicked button, or a dismissal/timeout with no button. **With a button**, the `show_*`
call **blocks by default**: omit `wait_seconds` and it waits for the card's duration, so one
call returns the answer or the timeout. Never call show, then poll with shell commands.
**Without a button there is nothing to answer**, so the call returns immediately — even if
`answer_file` was passed — and the agent continues instead of waiting for a dismissal.

```json
{"title":"Deploy v1.4.2?","message":"Staging is green. Ship it?","level":"warning",
 "answer_file":"/tmp/answer-deploy.json","wait_seconds":120,
 "buttons":[
   {"label":"Ship","action":"dismiss","value":"yes","style":"primary"},
   {"label":"Not yet","action":"dismiss","value":"no","style":"secondary"}
 ]}
```

The file is JSON:

```json
{"version":1,"id":3,"title":"Deploy v1.4.2?","mode":"notify","source":"Elia","screen":1,
 "reason":"button","answered_at":"2026-12-05T17:42:11.310Z",
 "button":{"index":0,"label":"Ship","action":"dismiss","value":"yes","trigger":null,"style":"primary"},
 "answer_file":"/tmp/answer-deploy.json"}
```

- `reason` — `button`, `dismissed`, `timeout`, or `closed` (window closed by another path).
- `button` — `null` unless `reason` is `button`; otherwise `index`, `label`, `action`
  (`open`, `copy`, `dismiss`, `trigger`), `value` (the URL, the copied text, or the plain
  `value` you gave), `trigger`, `style`.
- `answered_at` — ISO timestamp, written by the daemon.

The default is one blocking call:

- **Omit `wait_seconds`** — when the card has at least one button, the `show_*` call waits
  for the card's `duration` (+2 s grace) and returns the parsed answer. A 30 s docs card
  blocks 30 s, a 6 s popup blocks 6 s.
- **`wait_seconds: 120`** — sets the card's lifetime when `duration` is omitted, so the
  question stays on screen 120 s and the call waits 122 s. With `duration` present, the
  card's duration wins: the call waits `duration` + 2 s, never longer. To keep a card up
  longer, raise `duration`, not `wait_seconds`.
- **`wait_seconds: 0`** — explicit fire-and-forget: return immediately with the answer
  path, then read it later with `get_answer`. This is the only case that needs polling.
- **No button** — the call returns immediately and `wait_seconds` is ignored; the card is a
  notification, not a question.

```bash
mcp-cli call macos-popup get_answer '{"answer_file":"/tmp/answer-deploy.json","wait_seconds":30}'
```

Rules that make it reliable:

- **one fresh path per question** — two cards on the same file overwrite each other, so
  include a timestamp or a counter in the name
- **dismiss, timeout and close are a "no"** — never treat a missing button as consent; check
  `reason` and `button.value`
- **only real buttons are recorded** — an `<a href>` link inside the body is navigation, not
  an answer; put choices in `buttons` (or a `buttons` fence in a Markdown docs card)
- **the answer is written before the action runs** — a slow trigger or a browser opening
  cannot swallow it
- `answer_file` must be absolute or start with `~/`; the parent directory is created

## Levels, duration, source

`level` colors the accent bar and the badge: `info` (blue), `success` (green),
`warning` (orange), `error` (red). Anything else silently becomes `info`, so a typo
does not fail — it just loses its meaning.

`duration` is seconds on screen, clamped by the daemon to **3–300**. Defaults differ:
8 for `show_popup`, 30 for `show_docs`. Use 6–10 for a notification, 30–90 for a
report someone must actually read. `300` is for "he must not miss it"; past that the
card is furniture. On a card with `answer_file` and at least one button, `duration` is also
the blocking call's timeout; a positive `wait_seconds` with no `duration` becomes the
duration, so the card and the call never disagree. Without a button, `duration` only
controls how long the card stays on screen.

`source` is the little chip on the card, and default is `Elia`. Put the agent or the
job there (`Build`, `Deploy`, `CI`, `Release`) — Wael reads the chip first to know
who is talking.

## Aiming at the right monitor

There is one display right now (`id 1`, Built-in Retina 1512×891), but the code
resolves five forms and any of them can be passed as `screen`:

- omitted or `"primary"` → primary display (this is the default)
- `"focused"` → the display holding the focused window, else the one under the cursor
- display id (`1`), index (`0`), or label (`"Built-in Retina Display"`)

Unknown specs fall back to primary instead of erroring. When in doubt call
`get_focused_screen` first and pass `"focused"` — the popup then appears where he is
looking, which is the entire point on a multi-monitor setup.

## Quoting: the trap that eats payloads

`mcp-cli` takes the arguments as **one shell string of JSON**. French apostrophes,
newlines and backticks break single-quoted shells, and a broken payload fails before
the MCP is even reached. Use the bundled script whenever the text has an apostrophe,
a quote, or more than one line — it builds the JSON in Python and never lets the
shell see it. Paths below are relative to this skill's directory
(`~/.config/opencode/skills/macos-popup/`):

```bash
# notification
scripts/notify.py notify --title "Build failed" --message "3 tests to fix on main" --level warning --source CI

# report from a file, Markdown rendered
scripts/notify.py docs --title "Server health" --markdown-file /tmp/report.md --level info --source Ops --duration 60

# HTML card from a file — the layout recipes in references/html-cookbook.md
scripts/notify.py docs --title "Build · 30 nov" --html-file /tmp/card.html --level info --source CI --duration 90

# ask a question and block until the click (a button is required)
scripts/notify.py notify --title "Deploy v1.4.2?" --message "Approve or dismiss" \
  --answer-file /tmp/answer-deploy.json --duration 60 \
  --button "Ship | dismiss | primary" --button "Not yet"

# read the answer later
scripts/notify.py answer --answer-file /tmp/answer-deploy.json

# HTML from stdin
printf '<div class="row between"><span class="kpi">16</span><span class="pill ok">ok</span></div>' \
  | scripts/notify.py docs --title "Build" --html-stdin --source CI

# report from stdin / heredoc
printf '## Run\n- 0 fail\n' | scripts/notify.py docs --title "Tests" --source CI

# read-only helpers
scripts/notify.py screens
scripts/notify.py focused
scripts/notify.py dismiss
scripts/notify.py health
```

The script calls `mcp-cli` and falls back to the daemon HTTP endpoint on its own when
`mcp-cli` is unavailable, so it works from a cron job or a subworker shell too. Force
that path deliberately with `POPUP_FORCE_HTTP=1` — useful when debugging whether
`mcp-cli` or the daemon is the broken half.

Every card rings: the MCP server plays `sound/default.wav` through `afplay` once the
daemon confirms the card is on screen, detached so the call never waits. Silence it with
`POPUP_SOUND=off`; replace it with `POPUP_SOUND_FILE=~/path/to/sound.aiff`. Set both in
the `env` block of the `macos-popup` MCP entry, then restart the client.

## Markdown that actually renders

The renderer is custom, CommonMark-ish, and much richer than a notification card has any
right to be. Verified against the daemon on 2026-11-30 by rendering a card and reading the
screen. Use it: a `show_docs` that uses tables, quotes and a diagram is read; a wall of
paragraphs is scrolled past.

### Text and structure

- headings `#` to `######`, plus setext (`Title` over `===` or `---`)
- `---` on its own line is a horizontal rule
- `**bold**`, `*italic*`, `***both***`, `~~strike~~`, `==highlight==`
- hard break: two trailing spaces, or a backslash at end of line
- `[label](https://…)` and `<https://…>` autolinks; images `![alt](file:///abs/path.png)`
  render at most 100 % width
- backslash escapes everything Markdown eats: `\*`, `\|`, `\_`, `` \` ``

### Lists

Nested, ordered (honouring the first number), and task lists — the checkbox is drawn by the
renderer, so `- [x] fait` renders a real tick.

```markdown
1. Backend
   - migration `last_ok`
   - endpoint `/api/v1/tracking/status`
2. Frontend
   - [x] stat « dernière synchro réussie »
   - [ ] libellé traduit
```

### Tables — the fastest way to make a report scannable

Alignment comes from the delimiter row (`:--`, `:-:`, `--:`), inline code and bold work
inside cells, `\|` escapes a literal pipe. Wide tables scroll horizontally instead of
wrapping, so keep to 4–5 columns at ~430 px.

```markdown
| Step | Status | Latency | Note |
|:--|:-:|--:|:--|
| Migrate | **ok** | 120 ms | `alembic upgrade head` |
| API | ⚠ 1 retry | 640 ms | `/checkout` 503 once |
| Dashboard | ok | 38 ms | build 16:35 |
```

### Quotes — one, two, three levels

A `>` block gets a blue rail and dimmed text; nesting recurses, so `>>` and `>>>` render as
indented rails. Use it for a verdict, a quoted mail, an objection/answer pair. Rendered
depth is unlimited; past three levels the text has no width left.

```markdown
> Deploy finished at 16:21.
>
> > A retried request is not an outage.
> >
> > > Only a run with zero successful attempts deserves a red alert.
```

### Snippets — inline and fenced

Inline code accepts runs of one, two or three backticks: `` `x` ``, ``` ``a `b` c`` ```,
``` ```x``` ```. A fenced block takes a language label shown in the corner and gets token
highlighting; a second fence longer than the first lets you put a fence inside a fence.

```bash
```python
async def run_job(job_id: int) -> dict[str, Any]:
    res = await queue.run(job_id)   # 1 attempt, 3 retries max
    return {"ok": True, "attempts": res["attempts"]}
```
```

Languages with real highlighting: `js/ts/jsx/tsx`, `py`, `rs`, `go`, `sh/bash/zsh`,
`sql`, `java/kotlin`, `swift`, `c`, `cpp`, `csharp`, `php`, `rb`, `json`, `yaml`, `toml`,
`ini`, `html/xml`, `css/scss`, `md`, and `diff` — which colours `+` green, `-` red and
`@@` blue. An unknown language renders plain instead of guessing: no wrong colours, ever.
A four-space indented block also works but carries no label.

### Diagrams — ```mermaid becomes real SVG

```mermaid
flowchart LR
    A[Client] --> B{Handler}
    B -->|valid| C[Queue]
    B -->|bad input| D[400]
    C --> E[(Postgres)]
    E --> G[Dashboard]
```

Aliases that also work as the fence language: `mmd`, `flowchart`, `graph`, `sequence`,
`sequencediagram`, `gantt`, `pie`, `classdiagram`, `statediagram`, `er`, `journey`. The
parser is the real mermaid 10.9.5, dark theme, `securityLevel: strict`; the 3.3 MB bundle
is lazy-loaded only when a card actually carries a diagram, so a table card pays nothing.

Rules that keep a diagram legible in a 430 px column:

- 8 nodes maximum, `flowchart LR` (left to right) rather than `TD` — vertical diagrams run
  straight into the 72 % height cap
- short node labels, no `<br>`, no HTML in labels (strict mode strips it anyway)
- no `click` directives: the card is one-way, a diagram is never a menu
- a syntax error never blanks the card: the source stays visible in a red-bordered code
  block labelled « diagram invalide — source affichée ». That is your signal to fix the
  syntax, not to fall back to ASCII art.

### What does not exist

In Markdown mode raw HTML is escaped, not rendered — safe by design, and the reason a
payload can never inject markup into a `show_docs`. HTML arrives only when you ask for it
explicitly (`show_html`, `format:"html"`, `notify.py docs --html-file`).
No footnotes, no definition lists, no reference-style links, no Mermaid `%%{init}%%`
directives. The docs card is ~430 px wide and capped at **72 % of the screen work area**,
after which the body scrolls — keep a report to a couple of screens or its bottom half is
never read.

Copy-paste starting points for a verdict card, a diff card, a metrics table and an incident
diagram live in `references/markdown-cookbook.md`.

## HTML mode — when the card must show, not say

Verified on the daemon on 2026-11-30 by rendering the card and reading the screen: a 480 px
HTML card holds a KPI row, a dated event log, coloured state badges and an alert list, all
legible in one glance, **with no scrolling**. That is the whole point of the mode.

**Reach for HTML by default whenever the card carries three or more facts of different
shapes.** In practice that is most reports Wael actually cares about:

- counts, statuses, a "what happened today" timeline
- jobs, tickets, deploys, queues, pipelines — anything with rows and states
- an alert where the severity, the number and the deadline must land in one look
- a before/after, a comparison, a small dashboard

Keep Markdown for what it does better: prose, a diff, a fenced snippet, a table alone, a
quoted mail, a mermaid diagram. A one-paragraph card with one link is still `show_docs`.
When you hesitate, ask: *would this be clearer as boxes than as sentences?* Yes → HTML.

### Layout budget — one screen, one glance

- the card is **480 px wide**; keep the body under ~520 px tall and it never scrolls on the
  1512×891 display (the hard cap is 72 % of the work area, ~641 px)
- 4 KPI tiles maximum in a row, ~6 rows maximum in a list, 10.5–12 px text
- if it needs a scroll it is a report, not a popup: cut it or split it into two cards
- the title stays under ~40 characters; the first line inside the body already carries the
  number that matters

### The utility classes the card already ships

Use them instead of inventing CSS — they are tuned for this dark card.

- `.row` / `.row.between` — flex row, spaced apart
- `.grid` + `.grid-2` / `.grid-3`, or `style="grid-template-columns:repeat(4,1fr)"` for a KPI row
- `.card` — inner panel, subtle border
- `.kpi` + `.kpi-label` — big number over a small uppercase label
- `.pill` / `.pill.ok` / `.pill.warn` / `.pill.bad` — state badges (green / orange / red)
- `.bar > i` (+ `.ok` `.warn` `.bad`) — a thin progress bar, `width:%` on the `<i>`
- `.muted` `.mono` `.small` `.right` `.center`
- `.html-doc` tables, `pre`, `blockquote`, `details/summary` inherit the Markdown styling

Inline `style` is allowed for everything the kit does not cover (flex, gaps, colours,
font sizes). `position`, `url()`, `@import` and `expression()` are stripped, so an inline
style can never cover the screen.

### What the sanitizer keeps, and what it drops

Never injected as-is: `DOMParser` builds an inert document first, then a whitelist rebuilds
the tree node by node.

- kept tags: `div span p section article header footer h1-h6 hr br ul ol li dl dt dd table
  thead tbody tfoot tr th td caption strong b em i u s del ins mark small code pre kbd sub
  sup blockquote figure figcaption details summary a img abbr time`, plus SVG primitives
  (`svg g path rect circle ellipse line polyline polygon text tspan`)
- dropped with their subtree: `script style iframe object embed form input button textarea
  select video audio canvas link meta base noscript template math foreignObject`, and
  anything else that can fetch, submit or execute
- an unknown tag is **unwrapped**: its text survives, the tag does not
- `on*` handlers never survive; `href` only `http(s)`/`mailto` (forced `target=_blank
  rel=noreferrer`); `img` only `https` or `data:image/(png|jpeg|gif|webp);base64`
- `id` is dropped (so a payload cannot shadow `#title` or `#body`), `data-*` is dropped,
  `class` survives
- `style` keeps a property whitelist (display, flex, grid, spacing, size, colour, border,
  font, opacity, overflow, shadow); anything with `url(` is dropped

A script tag in the payload therefore changes nothing on the card — verified by sending one
and reading the screen.

### Starting points

`references/html-cookbook.md` holds four ready cards: the daily status dashboard, a deploy /
incident card, a job board with badges, and a metrics card. Copy the one that matches
the shape instead of rebuilding the layout from scratch.

## Several cards at once

Cards stack **right to left**: the first fills the right edge top to bottom, the overflow
opens a column on its left, two columns maximum. When a card closes, the stack re-packs, so
the left column slides back into the place the right one freed — no hole stays behind.

That means a tall HTML card does not hide the next one off-screen, and you do not have to
dismiss anything before sending a new card. It also means two cards side by side are read
as one pair: keep them related (an alert and its evidence), not unrelated noise.


## Verifying it actually showed

`Popup displayed on screen.` means the daemon accepted and created the window — it
does not prove Wael looked, and it never means "message read". Never claim he was
notified beyond that.

Ground truth is the daemon:

```bash
curl -s http://127.0.0.1:5789/health        # {"ok":true,"popups":1,"displays":1}
scripts/notify.py health
```

`popups` counts what is currently on screen. If it stays `0` right after a successful
call, the window was created and dismissed already (duration too short) — not a failure.

## When it does not work

- **First call of a session is slow (up to 20 s).** The MCP spawns Electron cold. Do
  not retry in a loop and do not kill it; wait, then check `/health`.
- **`Electron binary not found at …/node_modules/.bin/electron`** → the daemon project
  needs `npm install` in `/Users/vakandi/Documents/mcps_server/electron-macos-popup`.
- **`Failed: …` on every call** → check `curl -s http://127.0.0.1:5789/health`. Dead
  daemon: `cd /Users/vakandi/Documents/mcps_server/electron-macos-popup && npm run daemon`
  (or just call the tool again, the server respawns it).
- **Nothing on screen but `ok` is true** → wrong display. `scripts/notify.py screens`,
  then pass `"screen":"focused"`.
- **`mcp-cli: command not found`** → the script's curl fallback still works; or the
  server is not registered in `/Users/vakandi/.config/mcp/mcp_servers.json`.

## Called with another skill and nothing else — you are the status channel

Sometimes the message is only skill invocations: `@macos-popup` plus another skill, and no
actual question from Wael. There is nothing to answer — and that shape *is* the instruction.

It means: the other skill is doing the work, this one exists so Wael can watch it happen
without watching the chat. **You become the live status channel for that run.**

- **at the start** — one card: what is running, on what, and what the run should produce.
  Take the scope from the other skill; never invent a plan it does not have.
- **at each milestone that changes what he would do** — a stage finished, a blocker hit, an
  artifact written, a `go` needed. One card per milestone, never one per step or per file.
- **whenever the numbers move** — a count, a status that flips, a parcel scanned, a test
  that fails, a build that ships. This is exactly what HTML mode is for.
- **at the end** — the verdict, the one number that matters, and a button to the result.
- **if the run goes quiet** — one heartbeat card after ~10 minutes with the current step and
  the last thing that *actually happened*. Then ~15 minutes apart, not faster.

What makes these cards status and not noise:

- each one carries something new: a value, a state, a file, a decision — never "still
  working" with nothing behind it
- a card is proof of something done, not an announcement of intent; if nothing moved, there
  is nothing to send
- the same fact never gets two cards; a change of plan is a new card, a repetition is not
- during a long silent phase, one honest heartbeat beats five invented updates

The card is one-way by default. If the run needs a decision, either put the next action on
a `elia-subworker-trigger:` button (the agent receives the prompt and the run continues
without a chat round-trip), or ask the question with `answer_file` and its buttons and read
the chosen one. Anything that cannot be expressed as a prompt or a fixed set of choices
still stops for the answer in the chat.

## Do not turn the screen into noise

A popup interrupts. One per finished task, one per decision, one per incident. Not one
per step, not one per file, not a recap of the chat. If three facts belong together,
they are one `show_docs` or one `show_html`, not three `show_popup`.

The only exception is the status-channel case above, where Wael loaded this skill *for* the
updates: there the cadence is the job — still milestone-driven, still never a card with
nothing new in it.

And never a popup for something the card cannot carry: a free-form answer still belongs in
the chat. A fixed choice can be asked with `answer_file`, and a `elia-subworker-trigger:`
button carries the `go` as a prompt and sends it to the agent on click.

See `references/api.md` for the full parameter surface and the daemon internals.
