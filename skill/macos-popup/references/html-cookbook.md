# HTML cookbook

Four cards you can copy verbatim and fill. Every one renders in the 480 px card, on one
screen, without scrolling. Verified on the daemon on 2026-11-30 by opening the card and
reading the screenshot, not by trusting the markup.

Rules that make all four work:

- **one screen** — body stays under ~520 px tall; if you have more, cut facts, do not scroll
- **the number first** — the biggest text on the card is the value Wael would ask for
- **state is a badge, never a sentence** — `.pill.ok/.warn/.bad`, not "le statut est bon"
- **rows carry a name + an id + a state**, in that order; the id is `.mono`
- **no chart** — a row of KPI tiles and a sorted list read faster than a graph at this size
- the card is sanitized: `id`, `data-*`, `position`, `url()` never survive — do not build a
  layout that depends on them

Send with:

```bash
scripts/notify.py docs --title "…" --html-file /tmp/card.html --level info --source … --duration 90
```

---

## 1. Daily dashboard — "what happened today"

The shape that earned the mode: header + KPI row + event log + alert list + footer. Use it
for a daily check, a run summary, a mailbox pass.

```html
<div class="row between">
  <div>
    <div class="kpi-label">RMA · lundi 30 novembre</div>
    <div style="font-size:16px;font-weight:700;letter-spacing:-0.01em">16 dossiers ouverts</div>
  </div>
  <span class="pill ok">5 mails aujourd'hui</span>
</div>

<div class="grid" style="grid-template-columns:repeat(4,minmax(0,1fr));margin-top:8px">
  <div class="card" style="padding:6px 8px"><div class="kpi-label">En cours</div><div class="kpi" style="font-size:18px">8</div></div>
  <div class="card" style="padding:6px 8px"><div class="kpi-label">À déposer</div><div class="kpi" style="font-size:18px;color:#ffbf5a">5</div></div>
  <div class="card" style="padding:6px 8px"><div class="kpi-label">Enlèvement</div><div class="kpi" style="font-size:18px;color:#63e884">01/12</div></div>
  <div class="card" style="padding:6px 8px"><div class="kpi-label">Nouveaux</div><div class="kpi" style="font-size:18px">1</div></div>
</div>

<div class="kpi-label" style="margin-top:10px">Aujourd'hui</div>
<div style="margin-top:3px">
  <div class="row" style="gap:6px;margin:2px 0">
    <span class="pill" style="background:rgba(10,132,255,.18);color:#6cb6ff;width:48px;justify-content:center">HP</span>
    <span class="mono muted" style="width:44px;flex:0 0 auto">08:01</span>
    <span class="small">CSO <b>BXPS5239-01</b> confirmé</span>
  </div>
  <div class="row" style="gap:6px;margin:2px 0">
    <span class="pill" style="background:rgba(255,159,10,.18);color:#ffbf5a;width:48px;justify-content:center">Acer</span>
    <span class="mono muted" style="width:44px;flex:0 0 auto">12:16</span>
    <span class="small">Neo 18 · clavier HS, renvoi SAV</span>
  </div>
</div>

<div class="row between" style="margin-top:10px">
  <span class="kpi-label">À déposer · étiquettes reçues</span>
  <span class="pill bad">4 dorment depuis 10-11 j</span>
</div>
<div style="margin-top:3px">
  <div class="row between" style="margin:2px 0">
    <span class="small"><b>Samsung</b> <span class="mono">8R50421883324</span></span>
    <span class="pill bad">11 j</span>
  </div>
</div>

<div class="row between" style="margin-top:9px">
  <span class="small muted">Colissimo valables jusqu'au <b>09/12</b></span>
  <span class="small muted">OpenRF · 30/11 17:45</span>
</div>
```

Notes: the time column needs `width:44px;flex:0 0 auto` — at 32 px "08:01" wraps onto two
lines and the whole list doubles in height. That is the one spacing bug that bit us.

---

## 2. Deploy / incident — verdict in the first line

For "it shipped", "it broke", "it is blocked". One badge, three facts, one action.

```html
<div class="row between">
  <div>
    <div class="kpi-label">elia.run · production</div>
    <div style="font-size:16px;font-weight:700">Déployé en 4 min 12</div>
  </div>
  <span class="pill ok">sain</span>
</div>

<div class="grid grid-3" style="margin-top:8px">
  <div class="card" style="padding:6px 8px"><div class="kpi-label">Commit</div><div class="mono">682082f</div></div>
  <div class="card" style="padding:6px 8px"><div class="kpi-label">Erreurs 24 h</div><div class="kpi" style="font-size:18px">0</div></div>
  <div class="card" style="padding:6px 8px"><div class="kpi-label">p95</div><div class="kpi" style="font-size:18px">212<span style="font-size:11px;font-weight:500"> ms</span></div></div>
</div>

<div class="row between" style="margin-top:8px">
  <span class="small"><span class="pill bad" style="margin-right:6px">1</span>warning : migration <span class="mono">last_ok</span> non appliquée</span>
</div>

<div class="row" style="margin-top:8px;gap:6px">
  <span class="pill ok">tests 42/42</span>
  <span class="pill ok">build 38 s</span>
  <span class="pill warn">1 alerte</span>
</div>
```

---

## 3. Dossier board — rows with a face, a state and an age

Best for 4–6 items you would otherwise list in prose: RMA dossiers, tickets, PRs, invoices.

```html
<div class="row between">
  <div class="kpi-label">Dossiers actifs</div>
  <span class="pill">6</span>
</div>

<div class="card" style="margin-top:6px;padding:7px 9px">
  <div class="row between">
    <span class="small"><b>HP</b> · ZBook 8 G1ak · <span class="mono">5CG5502XRW</span></span>
    <span class="pill ok">enlèvement 01/12</span>
  </div>
  <div class="small muted" style="margin-top:2px">case 5167326561 · CSO BXPS5239-01 · UPS</div>
</div>

<div class="card" style="margin-top:6px;padding:7px 9px">
  <div class="row between">
    <span class="small"><b>Acer</b> · Helios Neo 18 · <span class="mono">NHQVEEF00D5262C5E47600</span></span>
    <span class="pill warn">sans étiquette</span>
  </div>
  <div class="small muted" style="margin-top:2px">case 261128-005447 · form 28/11 · facture 2 299 €</div>
</div>

<div class="card" style="margin-top:6px;padding:7px 9px">
  <div class="row between">
    <span class="small"><b>Samsung</b> · S26 Ultra · <span class="mono">8R50420681303</span></span>
    <span class="pill bad">11 j sans dépôt</span>
  </div>
  <div class="small muted" style="margin-top:2px">étiquette 19/11 · valable jusqu'au 09/12</div>
</div>
```

---

## 4. Metrics card — no chart, just ranked numbers

When the question is "how much / how many", tiles plus a ranked list beat any graph at
480 px. Bars are optional and must stay decorative (`.bar > i` with `width:%`).

```html
<div class="kpi-label">Aujourd'hui</div>
<div class="row between" style="margin-top:2px">
  <span class="kpi">1 190 €</span>
  <span class="pill ok">+18 % vs hier</span>
</div>

<div class="grid grid-2" style="margin-top:8px">
  <div class="card" style="padding:6px 8px"><div class="kpi-label">Commandes</div><div class="kpi" style="font-size:18px">42</div></div>
  <div class="card" style="padding:6px 8px"><div class="kpi-label">Panier moyen</div><div class="kpi" style="font-size:18px">28 €</div></div>
</div>

<div class="kpi-label" style="margin-top:10px">Top sources</div>
<div style="margin-top:3px">
  <div class="row between" style="margin:2px 0"><span class="small">Google organique</span><span class="mono">612</span></div>
  <div class="row between" style="margin:2px 0"><span class="small">Direct</span><span class="mono">248</span></div>
  <div class="row between" style="margin:2px 0"><span class="small">X / Twitter</span><span class="mono">96</span></div>
</div>

<div class="row between" style="margin-top:9px">
  <span class="small muted">GA4 · 30/11 18:00</span>
  <span class="small muted">7 j</span>
</div>
```

---

## Filling a card from real data

Do not hand-type numbers you can query. The pattern that works:

1. pull the facts (dossiers, orders, mail counts, test results) with the tool that owns them
2. compute the three or four numbers the card will show — in a script, not in your head
3. render the HTML into `/tmp/card.html`
4. send it with `notify.py docs --html-file`
5. read the screenshot back once; if it scrolled, cut a section and resend

A card built from a query is a card you can defend. A card built from memory is a rumour with
a shadow.

## What not to do

- no `position:fixed` overlay, no `z-index` — stripped, and it was never the goal
- no `<script>`, no `<style>` block — dropped with their subtree, silently
- no `<iframe>` embed of a dashboard — dropped; send a button to the URL instead
- no `id=` anchor — dropped, so nothing can shadow the card's own `#title` / `#body`
- no emoji as a status — the pill colours already carry the meaning
- no more than 6 rows: past that, split into two cards or summarise
