# v2.3.0 — A chime for every card

Released 2026-12-07.

## Highlights

- **Every card now rings.** `show_popup`, `show_docs` and `show_html` play a short chime
  the moment the daemon confirms the card is on screen, so a popup landing on another
  display or Space is not silent.
- **`POPUP_SOUND=off` silences everything.** `0`, `false`, `no`, `none`, `disabled` and
  `mute` work too. Default is `on`.
- **`POPUP_SOUND_FILE` picks the sound.** Any file `afplay` understands, `~` expanded.
  Default is the bundled `sound/default.wav` (0.62 s, C6 + G6 chime).
- **Fire-and-forget.** `afplay` runs in its own process; the tool call never waits on it.
  The `answer_file` / `wait_seconds` blocking path is untouched.

## Behaviour

- Sound plays only for cards. `dismiss_all_popups`, `list_screens`, `get_focused_screen`
  and `get_answer` are silent.
- A missing or unreadable sound file logs one line to stderr and never fails the call.

## Upgrade

`npm install -g mcp-macos-popup@2.3.0`

## Files

- `server.py` — `_sound_enabled`, `_sound_file`, `_play_sound`, hooked in `_deliver`.
- `sound/default.wav` — bundled default chime.
- `README.md` — Sound section and MCP `env` example.
- Version carried over from 2.2.1 (this release also ships the answer-file work: blocking
  only when a button can answer, one timeout = the card duration).

# v2.2.1 — Block only when a button can answer

Released 2026-12-05.

## Highlights

- **The wait is now tied to the answering surface.** `show_popup`, `show_docs` and
  `show_html` block by default only when the card carries `answer_file` **and at least one
  real button**. The call waits for the card's `duration` (+2 s grace) and returns the
  clicked answer or the timeout.
- **No button, no wait.** A notification card — even with `answer_file` or an explicit
  `wait_seconds` — returns immediately. There is no user answer to collect, so the agent
  keeps working instead of sleeping until a dismissal or timeout.
- **One timeout.** The card's `duration` is the call's timeout. A positive `wait_seconds`
  with no `duration` becomes the card's lifetime; with both, `duration` wins.
  `wait_seconds: 0` stays fire-and-forget.
- **Every real button counts.** An explicit `buttons` entry on any card, or a fenced
  `` ```buttons `` block in a Markdown `show_docs`, makes the card interactive. An `<a
  href>` in an HTML body does not — it is navigation, not an answer.
- **`notify.py` follows the same rule.** New repeatable `--button "Label | target | style"`
  flag; `--wait` is omitted by default so the server's duration-based wait applies, and
  `--wait 0` still returns immediately. The HTTP fallback uses the same effective wait.

## Behaviour

- `answer_file` alone, without a button, only records `dismissed` / `timeout` / `closed`;
  it does not make the call wait.
- The server and `notify.py` compute the same effective wait, so a CLI timeout cannot kill
  a question the MCP server is still waiting on.
- `duration` is clamped to 3–300 by the daemon; the server uses the same clamp.

## Upgrade

`npm install -g mcp-macos-popup@2.2.1`

## Files

- `server.py` — `_has_answer_buttons`, button-aware `_timing`, updated tool descriptions.
- `skill/macos-popup/` — SKILL, API reference and `notify.py` aligned with the new rule.
- `README.md`, `RELEASE_NOTES.md` — documentation.

# v2.2.0 — Answers from cards

Released 2026-12-05.

## Highlights

- **Ask a question on a card.** `show_popup`, `show_docs` and `show_html` accept
  `answer_file` (absolute JSON path). The file is cleared when the card appears and written
  atomically exactly once: on a button click, or with `reason: dismissed / timeout /
  closed`. The answer carries `id`, `title`, `mode`, `source`, `screen`, `answered_at`, and
  the button (`index`, `label`, `action`, `value`, `trigger`, `style`).
- **Blocking or polling.** `wait_seconds` (0–300) on the `show_*` call blocks and returns
  the parsed answer in the tool result. The new `get_answer` tool reads the file later, or
  waits on it, for the non-blocking pattern.
- **Written before the action runs.** A slow trigger, browser open or clipboard write can
  never swallow the click. One card, one answer; later events are ignored.
- **Fresh path per question.** The daemon clears the target when the card is created, so a
  stale answer from a previous card cannot be read as the new one.
- **Skill, README and notify.py updated.** The bundled skill documents the payload and the
  two read patterns; `scripts/notify.py` gains `--answer-file`, `--wait` and an `answer`
  subcommand, including the HTTP fallback.

## Behaviour

- `answer_file` must be absolute or start with `~/`; the parent directory is created and the
  file is written mode 0600.
- `reason` is `button`, `dismissed`, `timeout`, or `closed`. A dismissal is **not** consent:
  check `reason` and `button.value`.
- Only real `buttons` are recorded. An `<a href>` in an HTML body stays navigation.

## Upgrade

`npm install -g mcp-macos-popup@2.2.0`

## Files

- `answers.js` — atomic answer writer (tmp + rename, 0600, mkdir).
- `main.js`, `popup.html`, `preload.js` — answer wiring on click, dismiss, timeout, close.
- `server.py` — `answer_file` / `wait_seconds` on the three card tools, `get_answer`.
- `README.md`, `RELEASE_NOTES.md`, `skill/macos-popup/` — documentation.

## Skill

The agent-facing skill is published in this repo and ships in the npm package:

- folder — https://github.com/vakandi/mcp-macos-popup/tree/main/skill/macos-popup
- single file — https://raw.githubusercontent.com/vakandi/mcp-macos-popup/main/skill/macos-popup/SKILL.md
- archive — https://github.com/vakandi/mcp-macos-popup/archive/refs/tags/v2.2.0.tar.gz

```bash
cp -R skill/macos-popup ~/.opencode/skills/macos-popup

# or, after npm install -g mcp-macos-popup
cp -R "$(npm root -g)/mcp-macos-popup/skill/macos-popup" ~/.opencode/skills/macos-popup
```

---

# v2.1.0 — Subworker triggers from cards

Released 2026-11-30.

## Highlights

- **Trigger a subworker from a card.** A Markdown link, an HTML `<a href>`, a `buttons` entry, or a ` ```buttons ` line can carry an `elia-subworker-trigger:` target. Clicking it sends a prompt to the Elia subworker system and animates the control while the run starts.
- **Elia mark on every trigger control.** Trigger buttons and trigger links now show the Elia icon, so a confirmation control is recognisable at a glance.
- **Two routing paths.** The daemon calls EliaTopBar on `127.0.0.1:5790`, which routes to `devin acp` or the Bun bridge according to the agent config. If EliaTopBar is not running, it falls back to the Bun bridge on `:5656`.
- **Optional follow-up URL.** Add `&url=https://...` to open a page after the trigger succeeds.
- **Skill and consumer agents updated.** The `macos-popup` skill documents the scheme; agents can end their runs with confirmation buttons.

## Grammar

`elia-subworker-trigger:<agent>?prompt=<percent-encoded>&url=<optional https URL>`

`+` must be `%2B`; `)` must be `%29` inside a Markdown link. The prompt is capped at 16,000 characters.

## Security

The trigger endpoint listens on localhost only and requires the Elia auth token. A trigger click confirms only the action written in the prompt; it never widens permissions (no send, reply, delete, commit, or push).

## Upgrade

`npm install -g mcp-macos-popup@2.1.0`

EliaTopBar v3.1.3 or newer is required for Devin routing. Older EliaTopBar builds still work through the Bun fallback.

## Files

- `main.js`, `popup.html`, `preload.js`, `server.py` — trigger parsing, UI, routing, schemas.
- `elia-icon.png` — Elia mark used by trigger controls.
- `README.md`, `skill/macos-popup/SKILL.md` — documentation.
