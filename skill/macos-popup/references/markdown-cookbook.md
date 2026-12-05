# Markdown cookbook for `show_docs`

Verified against the daemon on 2026-11-30. Every block below is copy-paste ready: write it
to a file and call

```bash
python3 scripts/notify.py docs --title "Titre court" --markdown-file /tmp/card.md \
  --level info --source Gilfoyle --duration 45
```

The four recipes cover the four things a card is actually used for: verdict, review,
incident, metrics. Keep each to two screens; the window stops at 72 % of the work area and
the rest scrolls.

## 1. Verdict — one decision, one table, one quote

````markdown
## Deploy v1.4.2 — live

| Field | Value |
|:--|:--|
| Commit | `682082f` |
| Status | **green** since 16:21 |
| Action | none — watch the error rate |

> Staging ran the full suite: 42/42, p95 212 ms.
>
> > Roll back only if the 5xx rate passes 1 % for ten minutes.

```buttons
Open elia.run | https://elia.run | primary
Copy the commit | copy:682082f
Close
```
````

`target` must be `http(s)://` to open the browser; anything else (a `file://` path
included) is treated as a `copy:` payload. A local report is reached through the dashboard
or a small local server, never through a button pointing at a file.

## 2. Review — a diff that reads in three seconds

````markdown
## `client.py` — 1 file, +9/−4

```diff
@@ request_retry
- timeout = 30            # one attempt
- retries = 0
+ timeout = 30            # per attempt
+ retries = 2
```

| Check | Result |
|:--|:-:|
| `py_compile` | ok |
| 401 without key | ok |
| timeout then retry | ok |
````

## 3. Incident — the smallest diagram that explains it

````markdown
## `POST /checkout` — 500 since 16:02

```mermaid
flowchart LR
    A[Client] --> B{Handler}
    B -->|valid| C[(Postgres)]
    B -->|timeout| D[503]
    C --> E[200]
```

> The upstream pool is exhausted: `pool_size=5`, and every request holds a connection
> across an external call. The fix is a shorter timeout, not a bigger pool.

| Probe | State | Last check |
|:--|:--|--:|
| `GET /health` | ok | 16:21 |
| `POST /checkout` | 500 | 16:21 |
````

## 4. Metrics — a table and nothing else

````markdown
## API — 24 h

| Metric | Value | Δ |
|:--|--:|--:|
| Requests | 6 812 | +4 % |
| 5xx | 3 | −2 |
| p95 | 812 ms | −40 ms |
| Uptime | 99.98 % | = |
````

## Rules of thumb

- **One idea per card.** A verdict and a changelog are two cards, or the second one is
  never read.
- **A table beats a bullet list** the moment there are three fields per item.
- **A quote is for someone else's words** — a vendor mail, an upstream status, a verdict you
  did not write. Your own conclusion goes in a paragraph or a table row, not in a rail.
- **A diagram earns its place only when it removes a sentence.** Eight nodes, `LR`, short
  labels; beyond that it is decoration.
- **A snippet is proof.** One fenced block with the real command or the real diff is worth
  a paragraph of claims.
- **Never a raw HTML tag, a footnote or a reference link** — they render literally or
  escape silently.
