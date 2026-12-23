"""One shell for every published page: the terminal bar, the page tabs, the price ticker, the
panes, and the bridge that hands Plotly figures built in Python to the browser.

The look (design.md at the repo root) is a pricing terminal: navy-black panes split by
hairlines, monospaced figures, and a monochrome interface so that the only hues on a page are
data (AWS orange, Azure blue, Google aqua). The stylesheet and runtime are static files,
docs/assets/site.css and site.js; this module writes the HTML around them.

Python cannot hand Plotly a theme colour: plotly.py rejects anything that is not a CSS colour,
and the colour must change when the reader switches between the dark and light theme. So the
builders draw with sentinel colours (TOK), and fig_payload() swaps each sentinel for a token
("@aws", "@ink2/0.12") that site.js resolves against the current theme.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
import json
import math
import re
from typing import cast

import numpy as np

from common import DOCS_DIR

REPO = "https://github.com/JarvisLee511/multi-cloud-ai-infrastructure-analysis"
PLOTLY_JS = "https://cdn.plot.ly/plotly-4.1.1.min.js"
FONTS = ("https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600"
         "&family=IBM+Plex+Sans:wght@400;500;600&display=swap")

# Sentinel colours: valid CSS for plotly.py, never drawn. fig_payload() maps them to tokens.
TOK = {
    "aws": "#000101", "azure": "#000102", "gcp": "#000103",
    "s4": "#000104", "s5": "#000105", "s6": "#000106", "s7": "#000107",
    "ink": "#000110", "ink2": "#000111", "muted": "#000112", "rule": "#000113",
    "axis": "#000114", "panel": "#000115", "good": "#000120", "critical": "#000121",
}
_BY_HEX = {v: k for k, v in TOK.items()}
_BY_RGB = {tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)): k for k, v in TOK.items()}
PROVIDER = {"AWS": TOK["aws"], "Azure": TOK["azure"], "GCP": TOK["gcp"]}
PROVIDER_LABEL = {"AWS": "AWS", "Azure": "Azure (Intelligent Cloud segment)",
                  "GCP": "Google Cloud"}
REFERENCE = dict(color=TOK["ink2"], width=1.5, dash="dash")   # reference lines (dataviz spec)
LINE = 2                                                       # series line width
MARKER = dict(size=8, line=dict(color=TOK["panel"], width=2))  # >= 8px, 2px surface ring


def rgba(sentinel: str, alpha: float) -> str:
    """A sentinel colour at an opacity; fig_payload() turns it into '@name/alpha'."""
    r, g, b = (int(sentinel[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


# The pages, in tab order; the key is the keyboard shortcut site.js binds.
PAGES = [
    ("index.html", "GPU prices"),
    ("trends.html", "Trends"),
    ("cloud.html", "Cloud costs"),
    ("market.html", "Market"),
    ("regional.html", "Regional"),
    ("analysis.html", "Event study"),
    ("outlook.html", "Outlook"),
]

_RGBA = re.compile(r"^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([0-9.]+)\s*)?\)$")
_MIDNIGHT = re.compile(r"^(\d{4}-\d{2}-\d{2})T00:00:00(?:\.0+)?$")


def _token(s: str) -> str:
    low = s.lower()
    if low in _BY_HEX:
        return "@" + _BY_HEX[low]
    m = _RGBA.match(low)
    if m:
        name = _BY_RGB.get((int(m[1]), int(m[2]), int(m[3])))
        if name:
            return f"@{name}/{m[4]}" if m[4] else "@" + name
    m = _MIDNIGHT.match(s)
    return m[1] if m else s


def _plain(v):
    """Figure dict -> plain JSON: typed arrays decoded, sentinels tokenised, NaN as null."""
    if isinstance(v, dict):
        if "bdata" in v and "dtype" in v:
            arr = np.frombuffer(base64.b64decode(v["bdata"]), dtype=np.dtype(v["dtype"]))
            if "shape" in v:
                arr = arr.reshape([int(x) for x in str(v["shape"]).split(",")])
            return _plain(arr.tolist())
        return {k: _plain(x) for k, x in v.items() if k != "template"}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, str):
        return _token(v)
    if isinstance(v, float):
        return None if math.isnan(v) else round(v, 6)
    return v


def fig_payload(fig) -> dict:
    """A Plotly figure as the JSON site.js draws: no in-canvas title, no fixed height (the
    pane sets it), no template (site.js themes it), colours as tokens."""
    d = cast(dict, _plain(json.loads(fig.to_json())))   # a figure is always a JSON object
    layout = d.get("layout", {})
    for k in ("title", "height", "width", "template"):
        layout.pop(k, None)
    d["layout"] = layout
    return d


def _json_script(payload: dict, target: str) -> str:
    text = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    return f'<script type="application/json" data-fig-for="{target}">{text}</script>'


_counter = {"n": 0}


def _uid(prefix: str) -> str:
    _counter["n"] += 1
    return f"{prefix}{_counter['n']}"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def panel(title: str, body: str, *, sub: str | None = None, foot: str | None = None,
          span: int = 12, pid: str | None = None, table: bool = True, cls: str = "") -> str:
    """One pane of the bento grid. `table` adds the Chart/Table switch (site.js)."""
    pid = pid or _uid("p")
    tools = ('<div class="panel__tools"><button type="button" class="btn" data-toggle-view '
             'aria-pressed="false">Table</button></div>' if table else "")
    sub_html = f'<p class="panel__sub">{sub}</p>' if sub else ""
    foot_html = f'<p class="panel__foot">{foot}</p>' if foot else ""
    return (f'<article class="panel span-{span} {cls}" id="{pid}" data-view="chart" '
            f'aria-labelledby="{pid}-h"><header class="panel__head">'
            f'<h2 class="panel__title" id="{pid}-h">{title}</h2>{sub_html}{tools}</header>'
            f'<div class="panel__body">{body}</div>{foot_html}</article>')


def figure_panel(fig, *, title: str, sub: str | None = None, foot: str | None = None,
                 span: int = 12, size: str = "", label: str | None = None,
                 fill: bool = False) -> str:
    """A pane holding a Plotly figure built in Python. `size`: '', 'sm', 'lg', 'tall', 'map'.
    `fill` stretches the chart to the height of a taller pane beside it."""
    cid = _uid("fig")
    cls = "chart" + (f" chart--{size}" if size else "") + (" chart--fill" if fill else "")
    aria = esc(label or title)
    body = (f'<div class="{cls}" id="{cid}" role="img" aria-label="{aria}"></div>'
            + _json_script(fig_payload(fig), cid))
    return panel(title, body, sub=sub, foot=foot, span=span, cls="panel--fill" if fill else "")


def page_filter(ranges: list[tuple[str, str]] | None = None, providers: bool = True,
                choices: list[tuple[str, str, list[tuple[str, str]]]] | None = None) -> str:
    """The filter row for pages whose figures are built in Python. Providers hide the traces
    whose meta.provider they name; a range narrows every date axis; each choice (key, label,
    options) shows only the traces whose meta[key] matches, the first option to start."""
    parts = []
    if providers:
        buttons = "".join(
            f'<button type="button" data-provider="{p}" aria-pressed="true">'
            f'<span class="pdot pdot--{p}" aria-hidden="true"></span>{n}</button>'
            for p, n in (("AWS", "AWS"), ("Azure", "Azure"), ("GCP", "Google")))
        parts.append('<div class="field"><span class="field__label" id="pf-prov">Providers</span>'
                     f'<div class="seg" role="group" aria-labelledby="pf-prov">{buttons}</div></div>')
    for key, label, options in choices or []:
        buttons = "".join(
            f'<button type="button" data-meta="{key}" data-value="{esc(v)}" '
            f'aria-pressed="{str(i == 0).lower()}">{esc(n)}</button>'
            for i, (v, n) in enumerate(options))
        parts.append(f'<div class="field"><span class="field__label" id="pf-{key}">{label}</span>'
                     f'<div class="seg" role="group" aria-labelledby="pf-{key}">{buttons}</div></div>')
    if ranges:
        buttons = "".join(
            f'<button type="button" data-from="{v}" aria-pressed="{str(i == 0).lower()}">{n}</button>'
            for i, (v, n) in enumerate(ranges))
        parts.append('<div class="field"><span class="field__label" id="pf-range">Range</span>'
                     f'<div class="seg" role="group" aria-labelledby="pf-range">{buttons}</div></div>')
    return ('<div class="filters" data-page-filter role="group" aria-label="Filters for every '
            'chart on this page">' + "".join(parts) + "</div>")


def add_events(fig, events, *, label: bool = True):
    """Dashed reference lines at dated events, labelled inside the top of the plot."""
    for when, text in events:
        fig.add_vline(x=when, line=REFERENCE)
        if label:
            fig.add_annotation(x=when, yref="paper", y=1, yanchor="top", xanchor="left",
                               xshift=4, text=text, showarrow=False,
                               font=dict(size=11, color=TOK["ink2"]))
    return fig


def stat(label: str, value: str, *, sub: str | None = None, provider: str | None = None,
         unit: str | None = None, hero: bool = False) -> str:
    """One figure tile. Text stays in the text inks; a provider is named by a dot beside it."""
    dot = f'<span class="pdot pdot--{provider}" aria-hidden="true"></span>' if provider else ""
    cls = "stat__value stat__value--hero" if hero else "stat__value"
    unit_html = f'<span class="stat__unit">{unit}</span>' if unit else ""
    sub_html = f'<p class="stat__sub">{sub}</p>' if sub else ""
    return (f'<div class="stat"><p class="stat__label">{dot}{label}</p>'
            f'<p class="{cls}">{value}{unit_html}</p>{sub_html}</div>')


def stats(tiles: list[str], *, sid: str | None = None, when: str | None = None,
          hidden: bool = False) -> str:
    """A row of tiles. `when` ("year=2024") shows the row only while the page filter's choice
    matches (site.js); `hidden` is its state before the page script runs."""
    ident = f' id="{sid}" aria-live="polite"' if sid else ""
    ident += f' data-when="{esc(when)}"' if when else ""
    ident += " hidden" if hidden else ""
    return f'<div class="stats span-12"{ident}>' + "".join(tiles) + "</div>"


def data_script(sid: str, payload) -> str:
    """Data for a page widget (report.js), as JSON that cannot close its <script>."""
    text = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    return f'<script type="application/json" id="{sid}">{text}</script>'


def static_table(cols: list[tuple[str, bool]], rows: list[list[str]], *, caption: str) -> str:
    """A plain data table: cols are (label, numeric); cells are trusted HTML."""
    head = "".join(f'<th scope="col"{" class=num" if num else ""}>{label}</th>'
                   for label, num in cols)
    body = "".join(
        "<tr>" + "".join(f'<td{" class=num" if num else ""}>{cell}</td>'
                         for (_, num), cell in zip(cols, row)) + "</tr>" for row in rows)
    return (f'<div class="tablewrap tablewrap--free"><table class="dt"><caption class="sr-only">'
            f'{esc(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody>'
            f'</table></div>')


# --------------------------------------------------------------------------- the shell


def _gpu_summary() -> dict | None:
    path = DOCS_DIR / "data" / "gpu.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _status(g: dict | None) -> str:
    if not g:
        return ('<p class="status"><span class="status__dot" data-state="stale" aria-hidden="true">'
                '</span><span class="status__label">No data</span></p>')
    names = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google"}
    prov = g.get("providers", {})
    stale = [f"{names[p]} from {v['week']}" for p, v in prov.items() if not v.get("current")]
    current = [names[p] for p, v in prov.items() if v.get("current")]
    state, label = ("stale", "Partial") if stale else ("good", "Live")
    text = (f"week of {g['newest_week']} · " + ", ".join(current) + " current"
            + (" · " + ", ".join(stale) if stale else "")
            + f" · {g['latest_points']:,} GPU prices")
    return (f'<p class="status"><span class="status__dot" data-state="{state}" aria-hidden="true">'
            f'</span><span class="status__label">{label}</span>'
            f'<span class="status__text">{esc(text)}</span></p>')


def short_label(label: str) -> str:
    """'8x A100 80GB node' -> '8x A100 80GB': the words before the first lower-case one."""
    words = []
    for w in label.split(" "):
        if re.fullmatch(r"[a-z]+", w):
            break
        words.append(w)
    return " ".join(words)


def _ticker(g: dict | None) -> str:
    """Cheapest on-demand price per GPU-hour for each machine class, host included."""
    if not g:
        return ""
    cols = g["class_prices"]["cols"]
    rows = [dict(zip(cols, r)) for r in g["class_prices"]["rows"]]
    names = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google"}
    items = []
    for c in g["classes"]:
        od = [r for r in rows if r["class_id"] == c["id"] and r["price_type"] == "ondemand"]
        if not od:
            continue
        best = min(od, key=lambda r: r["price_per_gpu"])
        short = short_label(c["label"])
        items.append(
            f'<li class="ticker__item"><span>{esc(short)}</span>'
            f'<span class="pdot pdot--{best["provider"]}" aria-hidden="true"></span>'
            f'<span>{names[best["provider"]]}</span><b>${best["price_per_gpu"]:,.2f}</b>'
            f'<span>{esc(best["region"])}</span></li>')
    if not items:
        return ""
    lst = "".join(items)
    return ('<div class="ticker" role="region" aria-label="Cheapest on-demand price per '
            'GPU-hour by machine class, host included" tabindex="0"><div class="ticker__track">'
            f'<ul class="ticker__list">{lst}</ul>'
            f'<ul class="ticker__list" aria-hidden="true">{lst}</ul></div></div>')


def _asset_version() -> str:
    h = hashlib.sha1()
    for name in ("site.css", "site.js", "gpu.js", "trends.js", "cloud.js", "report.js"):
        p = DOCS_DIR / "assets" / name
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


ICON = ("data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 32 32%22>"
        "<rect width=%2232%22 height=%2232%22 fill=%22%230a0e15%22/>"
        "<rect x=%226%22 y=%229%22 width=%2220%22 height=%223%22 fill=%22%23e9ebef%22/>"
        "<rect x=%226%22 y=%2215%22 width=%2214%22 height=%223%22 fill=%22%23e9ebef%22/>"
        "<rect x=%226%22 y=%2221%22 width=%229%22 height=%223%22 fill=%22%23e9ebef%22/></svg>")


def page(*, slug: str, title: str, description: str, headline: str, lede: str, body: str,
         meta: str | None = None, scripts: tuple[str, ...] = ()) -> str:
    g = _gpu_summary()
    v = _asset_version()
    built = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tabs = "".join(
        f'<a class="tab" href="{href}" data-key="{i}"'
        + (' aria-current="page"' if href == slug else "")
        + f'><kbd aria-hidden="true">{i}</kbd>{label}</a>'
        for i, (href, label) in enumerate(PAGES, start=1))
    meta_html = f'<p class="meta">{meta}</p>' if meta else ""
    page_js = "".join(f'<script src="assets/{s}?v={v}" defer></script>' for s in scripts)
    week = g["newest_week"] if g else "—"
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="color-scheme" content="dark light">
<link rel="icon" href="{ICON}">
<script>try{{if(localStorage.getItem("mcai-theme")==="light")document.documentElement.dataset.theme="light"}}catch(e){{}}</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS}">
<link rel="stylesheet" href="assets/site.css?v={v}">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="bar">
  <div class="bar__top">
    <a class="wordmark" href="index.html">Multi-Cloud AI Infrastructure</a>
    {_status(g)}
    <button type="button" class="btn" data-theme-toggle aria-pressed="false">Light</button>
  </div>
  <nav class="tabs" aria-label="Pages">{tabs}</nav>
  {_ticker(g)}
</header>
<main id="main" class="shell">
<header class="pagehead">
  <h1>{headline}</h1>
  <p class="lede">{lede}</p>
  {meta_html}
</header>
{body}
</main>
<footer class="foot"><div class="foot__inner">
  <p>Multi-Cloud AI Infrastructure Analysis, by Che-Wei (Jarvis) Lee ·
  <a href="{REPO}">source on GitHub</a><br>List prices from each provider's public pricing API,
  collected by an automated pipeline. Negotiated and committed-use discounts are not
  reflected.</p>
  <p class="foot__right">Built {built} · data through the week of {week}<br>
  Keys 1–7 switch pages · <a href="{REPO}/tree/main/data">the dataset</a></p>
</div></footer>
<script src="{PLOTLY_JS}" defer></script>
<script src="assets/site.js?v={v}" defer></script>
{page_js}
</body>
</html>"""


def write(slug: str, html_text: str) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / slug).write_text(html_text, encoding="utf-8")
    print(f"page -> docs/{slug}")
