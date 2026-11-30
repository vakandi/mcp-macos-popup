# v2.1.0 — Subworker triggers from cards

Released 2026-11-30.

## Highlights

- **Trigger a subworker from a card.** A Markdown link, an HTML `<a href>`, a `buttons` entry, or a ` ```buttons ` line can carry an `elia-subworker-trigger:` target. Clicking it sends a prompt to the Elia subworker system and animates the control while the run starts.
- **Elia mark on every trigger control.** Trigger buttons and trigger links now show the Elia icon, so a confirmation control is recognisable at a glance.
- **Two routing paths.** The daemon calls EliaTopBar on `127.0.0.1:5790`, which routes to `devin acp` or the Bun bridge according to the agent config. If EliaTopBar is not running, it falls back to the Bun bridge on `:5656`.
- **Optional follow-up URL.** Add `&url=https://...` to open a page after the trigger succeeds.
- **Skill and refund-ops updated.** The `macos-popup` skill documents the scheme; `refund-ops` now ends its runs with confirmation buttons.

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
