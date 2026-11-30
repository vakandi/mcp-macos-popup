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
## RMA Xiaomi 15 Ultra — étiquette reçue

| Champ | Valeur |
|:--|:--|
| Suivi | `XX123891042JB` |
| Statut 17TRACK | **InfoReceived** depuis le 20/11 |
| Action | déposer le colis avant le 04/12 |

> Le transporteur n'a scanné aucun mouvement : le colis est toujours chez l'expéditeur.
>
> > Ne pas relancer le SAV avant le premier scan, sinon la demande est classée sans suite.

```buttons
Ouvrir OpenRF | https://openrf.surfai.tech | primary
Copier le numéro | copy:XX123891042JB
Fermer
```
````

`target` must be `http(s)://` to open the browser; anything else (a `file://` path
included) is treated as a `copy:` payload. A local dossier is reached through the dashboard
or a small local server, never through a button pointing at a file.

## 2. Review — a diff that reads in three seconds

````markdown
## `tracking.py` — 1 fichier, +9/−4

```diff
@@ user_tracking_settings
- last_sync = now            # tentative
+ last_sync = now            # tentative
+ last_ok   = now            # reussie (>= 1 colis mis a jour)
```

| Contrôle | Résultat |
|:--|:-:|
| `py_compile` | ok |
| 401 sans clé | ok |
| sync filtrée sur 1 colis | ok |
````

## 3. Incident — the smallest diagram that explains it

````markdown
## `COL12481261127` — carrier introuvable

```mermaid
flowchart LR
    A[Commande 12] --> B{Numero}
    B -->|XX…JB| C[17TRACK accepte]
    B -->|COL…| D[Rejete]
    C --> E[(order_tracking)]
```

> `COL…` est une référence ICP, pas un numéro de colis : 17TRACK ne peut pas en déduire un
> transporteur. Le numéro réel est `44752923`.

| Colis | État | Dernière synchro |
|:--|:--|--:|
| `XX123891042JB` | en préparation | 16:21 |
| `COL12481261127` | rejeté | 16:21 |
````

## 4. Metrics — a table and nothing else

````markdown
## OpenRF — 24 h

| Métrique | Valeur | Δ |
|:--|--:|--:|
| Commandes suivies | 6 | +1 |
| Synchros réussies | 23/24 | −1 |
| Rejets transporteur | 1 | = |
| Latence p95 | 812 ms | −40 ms |
````

## Rules of thumb

- **One idea per card.** A verdict and a changelog are two cards, or the second one is
  never read.
- **A table beats a bullet list** the moment there are three fields per item.
- **A quote is for someone else's words** — a vendor mail, a carrier status, a verdict you
  did not write. Your own conclusion goes in a paragraph or a table row, not in a rail.
- **A diagram earns its place only when it removes a sentence.** Eight nodes, `LR`, short
  labels; beyond that it is decoration.
- **A snippet is proof.** One fenced block with the real command or the real diff is worth
  a paragraph of claims.
- **Never a raw HTML tag, a footnote or a reference link** — they render literally or
  escape silently.
