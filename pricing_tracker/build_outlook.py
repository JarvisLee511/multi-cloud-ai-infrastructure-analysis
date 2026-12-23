"""Build docs/outlook.html — forecast, AI momentum index, and the auto-generated market pulse.

1. Revenue forecast: log-linear trend on the last 8 quarters per provider, normal
   prediction intervals on the log scale, 12-quarter horizon. Azure is Microsoft's directly
   disclosed Azure revenue (from FY27, restated to 2024Q3); the Intelligent Cloud segment it
   replaced ended in 2026Q2. The AWS-vs-Google-Cloud crossover quarter is solved from the
   fitted trends. The page lets the reader refit on 4, 6, 8 or 12 quarters (report.js runs
   the same fit). Assumption-laden by design and labelled as such: constant growth, no
   saturation, no competitive response. Each published forecast is frozen in
   data/market_history/forecast_vintage_*.csv before new quarters are added, and the page
   scores it against what happened.
2. AI Momentum Index: a documented 0-100 composite built ONLY from this project's own
   datasets (GPU breadth, frontier-region reach, frontier price, capex acceleration, cloud
   revenue growth). The reader can re-weight it.
3. Market Pulse: an auto-written brief that refreshes with every run, on like-for-like
   machine prices, the chained price index and the launch timeline.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from common import REPO_ROOT, latest as latest_by_provider, load_general, load_history
import classes
import insights
import regions
import theme

MARKET_DIR = REPO_ROOT / "data" / "market_history"
NAMES = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
HORIZON = 12
FIT_WINDOW = 8
FIT_WINDOWS = [4, 6, 8, 12]
FRONTIER = {"H100", "H200", "B200", "B300", "GB200", "MI300X"}
WEIGHTS = {"GPU breadth (models)": 0.20, "Frontier reach (regions)": 0.25,
           "Frontier price ($/GPU-hr, median)": 0.15,
           "Capex acceleration (YoY %)": 0.20,
           "Cloud revenue growth (YoY %)": 0.20}


def dot(p: str) -> str:
    return f'<span class="pdot pdot--{p}" aria-hidden="true"></span>'


def _quarters(df: pd.DataFrame) -> pd.DataFrame:
    df["date"] = pd.PeriodIndex(df["quarter"], freq="Q").to_timestamp()
    df["t"] = (df["date"].dt.year - 2016) * 4 + df["date"].dt.quarter - 1
    return df.sort_values("t")


def _fin() -> pd.DataFrame:
    return _quarters(pd.read_csv(MARKET_DIR / "quarterly_financials.csv"))


def _azure() -> pd.DataFrame:
    """Azure revenue as Microsoft discloses it from FY27 (restated back to 2024Q3)."""
    az = pd.read_csv(MARKET_DIR / "azure_revenue.csv")
    az = az.rename(columns={"azure_revenue_musd": "revenue_musd"}).assign(provider="Azure")
    return _quarters(az)


def _series(df: pd.DataFrame, provider: str) -> pd.DataFrame:
    """The revenue series each provider is forecast on."""
    return _azure() if provider == "Azure" else df[df["provider"] == provider]


def _fit(d: pd.DataFrame, window: int = FIT_WINDOW) -> dict:
    d = d.dropna(subset=["revenue_musd"]).tail(window)
    slope, intercept = np.polyfit(d["t"], np.log(d["revenue_musd"]), 1)
    resid = np.log(d["revenue_musd"]) - (intercept + slope * d["t"])
    return {"a": intercept, "b": slope, "sigma": float(resid.std(ddof=2)),
            "last_t": int(d["t"].max()), "last_date": d["date"].max()}


def forecast_frame(fit: dict) -> pd.DataFrame:
    ts = np.arange(fit["last_t"] + 1, fit["last_t"] + 1 + HORIZON)
    dates = [fit["last_date"] + pd.DateOffset(months=3 * (i + 1)) for i in range(HORIZON)]
    point = np.exp(fit["a"] + fit["b"] * ts)
    band = 1.96 * fit["sigma"]
    return pd.DataFrame({"date": dates, "point": point,
                         "lo": point * np.exp(-band), "hi": point * np.exp(band)})


def fits_for(df: pd.DataFrame, window: int = FIT_WINDOW) -> dict:
    return {p: _fit(_series(df, p), window) for p in ("AWS", "Azure", "GCP")}


def crossover_quarter(fits: dict) -> str | None:
    """Solve where the GCP fitted line crosses the AWS fitted line."""
    a1, b1 = fits["AWS"]["a"], fits["AWS"]["b"]
    a2, b2 = fits["GCP"]["a"], fits["GCP"]["b"]
    if b2 <= b1:
        return None
    t_star = (a1 - a2) / (b2 - b1)
    year = 2016 + int(t_star) // 4
    q = int(t_star) % 4 + 1
    return f"{year}Q{q}"


def forecast_payload(df: pd.DataFrame) -> dict:
    """What report.js needs to refit the forecast: each provider's revenue series."""
    series = {}
    for p in ("AWS", "Azure", "GCP"):
        d = _series(df, p).dropna(subset=["revenue_musd"])
        series[p] = [[r.quarter, int(r.t), float(r.revenue_musd)] for r in d.itertuples()]
    return {"horizon": HORIZON, "window": FIT_WINDOW, "windows": FIT_WINDOWS, "history": 16,
            "names": NAMES, "series": series}


def backtest_rows(df: pd.DataFrame, window: int = FIT_WINDOW, folds: int = 6) -> list[dict]:
    """Rolling-origin backtest of the log-linear forecaster against a naive (last-value)
    baseline, on quarters whose answer is known. Azure is excluded: its directly disclosed
    series has too few quarters for six rolling origins."""
    rows = []
    for provider in ("AWS", "GCP"):
        d = (df[df["provider"] == provider].dropna(subset=["revenue_musd"])
             .sort_values("t").reset_index(drop=True))
        for h in (1, 4):
            err_model, err_naive = [], []
            for k in range(folds):
                end = len(d) - h - k
                train = d.iloc[end - window:end]
                actual = d.loc[end - 1 + h, "revenue_musd"]
                slope, intercept = np.polyfit(train["t"], np.log(train["revenue_musd"]), 1)
                pred = np.exp(intercept + slope * (train["t"].iloc[-1] + h))
                naive = train["revenue_musd"].iloc[-1]
                err_model.append(abs(pred - actual) / actual)
                err_naive.append(abs(naive - actual) / actual)
            rows.append({"provider": provider, "h": h, "model": np.mean(err_model) * 100,
                         "naive": np.mean(err_naive) * 100})
    return rows


def backtest(df: pd.DataFrame) -> str:
    rows = backtest_rows(df)
    return theme.static_table(
        [("Provider", False), ("Horizon", False), ("Log-linear MAPE", True),
         ("Naive MAPE", True), ("Better", False)],
        [[f'<span class="th-prov">{dot(r["provider"])}{NAMES[r["provider"]]}</span>',
          f"{r['h']} quarter{'s' if r['h'] > 1 else ''} ahead", f"{r['model']:.1f}%",
          f"{r['naive']:.1f}%", "trend model" if r["model"] < r["naive"] else "naive"]
         for r in rows], caption="Rolling-origin backtest errors")


def _class_latest(prices: pd.DataFrame) -> pd.DataFrame:
    return insights.latest_primary(classes.class_prices(prices, load_general()))


def momentum_index() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw component values and 0-100 scores per provider (best performer = 100)."""
    prices = load_history()
    latest = latest_by_provider(prices)
    od = regions.primary(regions.annotate(latest[(latest["price_type"] == "ondemand")]))
    node = _class_latest(prices)
    node = node[(node["class_id"] == "8x-h100") & (node["price_type"] == "ondemand")]

    fin = _fin()
    cap = pd.read_csv(MARKET_DIR / "quarterly_capex.csv").sort_values("quarter")
    cap_map = {"AWS": "amazon_capex_musd", "Azure": "microsoft_capex_musd",
               "GCP": "alphabet_capex_musd"}
    az_growth = pd.read_csv(MARKET_DIR / "azure_yoy_growth.csv")

    rows = {}
    for p in ("AWS", "Azure", "GCP"):
        d = od[od["provider"] == p]
        frontier = d[d["gpu_model"].isin(FRONTIER)]
        fr_price = node.loc[node["provider"] == p, "price_per_gpu"]
        col = cap_map[p]
        capex_growth = cap[col].tail(4).sum() / cap[col].iloc[-8:-4].sum() - 1
        f = fin[fin["provider"] == p].dropna(subset=["revenue_musd"])
        if p == "Azure":
            growth = az_growth["azure_yoy_growth_pct"].iloc[-1]
        else:
            growth = (f["revenue_musd"].iloc[-1] / f["revenue_musd"].iloc[-5] - 1) * 100
        rows[p] = {
            "GPU breadth (models)": d["gpu_model"].nunique(),
            "Frontier reach (regions)": frontier["region"].nunique(),
            "Frontier price ($/GPU-hr, median)": fr_price.median(),  # 8x H100 node
            "Capex acceleration (YoY %)": capex_growth * 100,
            "Cloud revenue growth (YoY %)": growth,
        }
    raw = pd.DataFrame(rows).T
    score = pd.DataFrame(index=raw.index)
    for col in raw.columns:
        if "price" in col.lower():
            score[col] = raw[col].min() / raw[col] * 100  # cheaper = better
        else:
            score[col] = raw[col] / raw[col].max() * 100
    score["AI Momentum Index"] = sum(score[c] * w for c, w in WEIGHTS.items()).round(1)
    return raw, score


def momentum_payload(raw: pd.DataFrame, score: pd.DataFrame) -> dict:
    units = {"GPU breadth (models)": "models", "Frontier reach (regions)": "regions",
             "Frontier price ($/GPU-hr, median)": "$ per GPU-hour",
             "Capex acceleration (YoY %)": "% YoY", "Cloud revenue growth (YoY %)": "% YoY"}
    return {"providers": list(raw.index), "names": NAMES, "components": [
        {"key": f"c{i}", "label": col.split(" (")[0], "unit": units[col],
         "weight": round(WEIGHTS[col] * 100),
         "raw": {p: round(float(raw.loc[p, col]), 3) for p in raw.index},
         "score": {p: round(float(score.loc[p, col]), 3) for p in raw.index}}
        for i, col in enumerate(raw.columns)]}


def buyers_guide() -> str:
    """The 'so what' for a GPU-compute buyer, every claim computed from the latest snapshot."""
    prices = load_history()
    latest = latest_by_provider(prices)
    node = _class_latest(prices)
    node = node[(node["class_id"] == "8x-h100") & (node["price_type"] == "ondemand")]
    h100 = node.groupby("provider")["price_per_gpu"].min()
    cheapest = h100.idxmin()

    pair = insights.spot_pairs(latest)
    disc = pair[pair["gpu_model"].isin(FRONTIER)].groupby("provider")["discount"].median()
    best_spot = disc.idxmax()

    od = regions.primary(regions.annotate(latest[latest["price_type"] == "ondemand"]))
    footprint = od.groupby("provider")["region"].nunique()
    widest = footprint.idxmax()
    others = ", ".join(f"{NAMES[p]} ${v:,.2f}" for p, v in h100.items() if p != cheapest)
    return f"""<ul class="brief">
<li><span class="brief__key">Training</span><span><b>Bursty and price-sensitive:</b>
{dot(cheapest)}{NAMES[cheapest]} lists the cheapest 8x H100 node, ${h100[cheapest]:,.2f} per GPU-hour
with the host included ({others}). {dot(best_spot)}{NAMES[best_spot]}'s spot tier has the deepest
median discount on frontier GPUs, {disc[best_spot]:.0%} off on-demand, for jobs that checkpoint
well.</span></li>
<li><span class="brief__key">Residency</span><span><b>Latency or data-residency bound:</b>
{dot(widest)}{NAMES[widest]} sells GPUs in the most full regions ({footprint[widest]}, edge zones
not counted). China is the exception; see the <a href="regional.html">regional page</a>.</span></li>
<li><span class="brief__key">Leverage</span><span><b>Negotiating:</b> the same machine lists at
very different prices across regions (see the <a href="index.html">premium strip</a>). If the
workload can move, quote the cheapest region's floor; list prices are ceilings at committed
volume.</span></li>
</ul>"""


def latest_revenue(df: pd.DataFrame) -> dict:
    """provider -> (quarter, revenue $M, YoY %) on the series each provider is forecast on."""
    out = {}
    for p in ("AWS", "Azure", "GCP"):
        d = _series(df, p).dropna(subset=["revenue_musd"]).sort_values("t")
        last = d.iloc[-1]
        prior = d[d["t"] == last["t"] - 4]
        yoy = ((last["revenue_musd"] / prior["revenue_musd"].iloc[0] - 1) * 100
               if len(prior) else float("nan"))
        out[p] = (last["quarter"], last["revenue_musd"], yoy)
    return out


def scorecard(df: pd.DataFrame) -> str:
    """Score every frozen forecast vintage against the quarters reported since. Each vintage
    is scored on the basis it was fitted on (Azure: the Intelligent Cloud segment)."""
    actual = df.dropna(subset=["revenue_musd"]).set_index(["provider", "quarter"])["revenue_musd"]
    names = {"AWS": "AWS", "Azure": "Azure (Intelligent Cloud)", "GCP": "Google Cloud"}
    out = []
    for path in sorted(MARKET_DIR.glob("forecast_vintage_*.csv")):
        v = pd.read_csv(path)
        rows = []
        for r in v.itertuples():
            a = actual.get((r.provider, r.quarter))
            if a is None:
                continue
            rows.append({"provider": r.provider, "quarter": r.quarter, "h": r.h,
                         "point": r.point_musd, "lo": r.lo95_musd, "hi": r.hi95_musd,
                         "actual": a, "err": (r.point_musd - a) / a * 100,
                         "naive": (r.naive_musd - a) / a * 100,
                         "inside": r.lo95_musd <= a <= r.hi95_musd})
        if not rows:
            continue
        n = len(rows)
        beat = sum(abs(x["err"]) < abs(x["naive"]) for x in rows)
        inside = sum(x["inside"] for x in rows)
        under = sum(x["err"] < 0 for x in rows)
        table = theme.static_table(
            [("Provider", False), ("Quarter", False), ("Forecast (95% band)", True),
             ("Actual", True), ("Forecast error", True), ("Naive error", True), ("In band", False)],
            [[f'<span class="th-prov">{dot(x["provider"])}{names[x["provider"]]}</span>',
              f"{x['quarter']} <span class='sub'>{x['h']} quarter{'s' if x['h'] != 1 else ''}"
              " ahead</span>",
              f"${x['point'] / 1000:,.1f}B <span class='sub'>${x['lo'] / 1000:,.1f}B to "
              f"${x['hi'] / 1000:,.1f}B</span>",
              f"<b>${x['actual'] / 1000:,.1f}B</b>", f"{x['err']:+.1f}%", f"{x['naive']:+.1f}%",
              "yes" if x["inside"] else "no"] for x in rows],
            caption=f"Forecast vintage {v['vintage'].iloc[0]} scored against actuals")
        last_q = max(x["quarter"] for x in rows)
        missing = set(v["provider"]) - {x["provider"] for x in rows if x["quarter"] == last_q}
        azure_note = (" Azure is scored on fewer quarters: that forecast was fitted on the "
                      "Intelligent Cloud segment, which Microsoft stopped reporting after 2026Q2."
                      if "Azure" in missing else "")
        out.append(f"""
<h3>How the {v['vintage'].iloc[0]} forecast did</h3>
<p>The forecast this page showed until new quarters arrived, frozen before they were added
(<code>{path.name}</code>) and scored against what was reported.</p>
{table}
<p class="callout">The trend model beat the naive last-value forecast in <b>{beat} of {n}</b>
checks, but the actual landed inside its 95% band in <b>{inside} of {n}</b>, and {under} of
{n} came in above the forecast: cloud growth accelerated past its own eight-quarter trend. The band
comes from scatter around a fixed trend, so it has no room for the trend itself bending, which is
what happened.{azure_note}</p>""")
    return "".join(out)


def pulse(df: pd.DataFrame, fits: dict) -> str:
    """The brief: like-for-like prices, the chained index, launches, data health, revenue,
    capex and the trend crossover, each one line, recomputed on every run."""
    prices = load_history()
    latest = latest_by_provider(prices)
    node = _class_latest(prices)
    node = node[(node["class_id"] == "8x-h100") & (node["price_type"] == "ondemand")]
    h100 = node.groupby("provider")["price_per_gpu"].min().sort_values()
    items = [("8x H100", "Cheapest node per GPU-hour, host included: " + " · ".join(
        f"{dot(p)}{NAMES[p]} <b>${v:,.2f}</b>" for p, v in h100.items()) + ".")]

    idx = insights.price_index(prices)
    last = idx.sort_values("week_of").groupby(["provider", "price_type"]).tail(1)
    moves = [f"{dot(r.provider)}{NAMES[r.provider]} {'spot' if r.price_type == 'spot' else 'on-demand'} "
             f"<b>{(r.relative - 1) * 100:+.1f}%</b> ({int(r.changed):,} of {int(r.matched):,} "
             "prices changed)"
             for r in last.sort_values(["price_type", "provider"]).itertuples()
             if pd.notna(r.relative) and r.matched]
    if moves:
        items.append(("Index", "Same SKU, same region, on the week before: " + "; ".join(moves)
                      + ". <a href=\"trends.html\">Chained index</a>."))
    tl = insights.timeline(prices)
    if len(tl):
        newest = tl[tl["week_of"] == tl["week_of"].max()]
        launches = newest[newest["kind"].isin(["model launch", "region launch",
                                               "model reaches region"])]
        if len(launches):
            shown = "; ".join(f"{NAMES[r.provider]} {theme.esc(r.subject)}"
                              for r in launches.head(6).itertuples())
            more = f" and {len(launches) - 6} more" if len(launches) > 6 else ""
            items.append(("Launches", f"Week of {newest['week_of'].iloc[0]}: {shown}{more}. "
                                      "<a href=\"trends.html\">Timeline</a>."))
    weeks = latest.groupby("provider")["week_of"].first()
    stale = weeks[weeks < weeks.max()]
    if len(stale):
        items.append(("Data", ", ".join(
            f"{NAMES[p]}'s prices are from the week of {w}: this week's fetch has not "
            "succeeded yet" for p, w in stale.items()) + "."))
    lr = latest_revenue(df)
    quarters = {q for q, _, _ in lr.values()}
    qlabel = quarters.pop() if len(quarters) == 1 else "Latest quarter"
    ratio = (f"; Google Cloud is growing {lr['GCP'][2] / lr['AWS'][2]:.1f} times as fast as AWS"
             if lr["AWS"][2] > 0 else "")
    items.append(("Revenue", f"{qlabel}: " + " · ".join(
        f"{dot(p)}{NAMES[p]} <b>${v / 1000:,.1f}B</b> ({g:+.0f}% YoY)"
        for p, (_, v, g) in lr.items()) + ratio + "."))
    cap = pd.read_csv(MARKET_DIR / "quarterly_capex.csv").iloc[-1]
    cap_total = cap[["amazon_capex_musd", "microsoft_capex_musd", "alphabet_capex_musd"]].sum()
    items.append(("Capex", f"Amazon, Microsoft and Alphabet together spent <b>${cap_total / 1000:,.0f}B"
                           f"</b> in {cap['quarter']}. <a href=\"analysis.html\">Capex chart</a>."))
    cross = crossover_quarter(fits)
    if cross:
        items.append(("Trend", f"If the last eight quarters' trends simply continued, Google Cloud's "
                               f"quarterly revenue would pass AWS's around <b>{cross}</b>: an "
                               "illustration of the growth gap, not a prediction."))
    return '<ul class="brief">' + "".join(
        f'<li><span class="brief__key">{k}</span><span>{v}</span></li>' for k, v in items) + "</ul>"


def build() -> None:
    df = _fin()
    fits = fits_for(df)
    cross = crossover_quarter(fits)
    raw, score = momentum_index()
    lr = latest_revenue(df)
    # Where each cloud stands; the crossover lives with the forecast, whose window moves it.
    tiles = [theme.stat(f"{NAMES[p]} revenue, {q}", f"${v / 1000:,.1f}B", provider=p,
                        sub=f"{g:+.0f}% on a year before")
             for p, (q, v, g) in lr.items()]
    window_seg = ('<div class="filters filters--plain" role="group" aria-label="Forecast settings">'
                  '<div class="field"><span class="field__label" id="fc-w-l">Quarters in the fit'
                  '</span><div class="seg" id="fc-window" role="group" aria-labelledby="fc-w-l">'
                  + "".join(f'<button type="button" data-value="{w}" aria-pressed='
                            f'"{str(w == FIT_WINDOW).lower()}">{w}</button>'
                            for w in FIT_WINDOWS) + "</div></div></div>")
    sliders = "".join(
        f'<div class="slider"><label for="mi-{c["key"]}">{c["label"]}</label>'
        f'<input type="range" id="mi-{c["key"]}" data-key="{c["key"]}" min="0" max="50" step="5" '
        f'value="{c["weight"]}"><output for="mi-{c["key"]}" id="mi-{c["key"]}-out">'
        f'{c["weight"]}</output></div>'
        for c in momentum_payload(raw, score)["components"])
    body = f"""<section class="bento" aria-label="Headline figures">{theme.stats(tiles)}
  {theme.panel("Market pulse", pulse(df, fits), sub="Rewritten from the data on every run.",
               span=7, table=False)}
  {theme.panel("If you are buying GPU compute today", buyers_guide(),
               sub="Every number from the latest weekly snapshot.", span=5, table=False)}
</section>
<section class="doc" aria-labelledby="fc-h">
<h2 id="fc-h">Revenue outlook</h2>
<p>A log-linear trend fitted on each provider's last quarters, projected twelve quarters ahead
with a 95% band. Pick the fit window: the trend, the band and the crossover quarter are
refitted in your browser.</p>
</section>
{window_seg}
<section class="bento" aria-label="Revenue forecast">
  {theme.stats([], sid="fc-stats")}
  {theme.panel("Quarterly revenue and forecast", '<div class="chart chart--lg" id="c-forecast" role="img" aria-label="Quarterly revenue with a twelve-quarter forecast and 95% band per provider"></div>',
               sub='<span id="fc-sub"></span>', span=12, pid="p-forecast",
               foot="Solid: reported. Dashed: the fitted trend. Shaded: its 95% band.")}
</section>
{theme.data_script("forecast-data", forecast_payload(df))}
<section class="doc" aria-labelledby="bt-h">
<p class="callout"><b>Assumptions, stated plainly.</b> Constant growth, no saturation, no
competitive or macro response: useful for sizing the growth gap, not for betting. Azure is
Microsoft's directly disclosed Azure revenue (from fiscal 2027, restated to 2024Q3), so all three
are closer to like for like than the old segment allowed, though Google Cloud still includes
Workspace.</p>
<h3 id="bt-h">How good is this forecaster? A rolling-origin backtest</h3>
<p>Before trusting an extrapolation, test it on quarters whose answer is known: refit the model
at six past origins and score its out-of-sample errors against a naive last-value forecast.</p>
{backtest(df)}
<p class="small">MAPE is the mean absolute percentage error over six rolling origins. The model has
to beat naive clearly at four quarters out to justify the fan above; one quarter ahead, revenue is
so persistent that almost nothing beats naive.</p>
{scorecard(df)}
<h2 id="mi-h">AI momentum index</h2>
<p>A composite built only from this project's own datasets: the weekly GPU price snapshots,
SEC-filed capex and segment revenue. Each component is scored against the best performer (100);
for frontier price, cheaper scores higher. Frontier set: {", ".join(sorted(FRONTIER))}. The
weights are judgment calls, so they are yours to move.</p>
</section>
<section class="bento" aria-label="AI momentum index">
  {theme.panel("Weights", f'<div class="sliders sliders--stack">{sliders}</div><p class="field__row"><button type="button" class="btn" id="mi-reset">Reset weights</button><span class="field__hint" id="mi-total"></span></p>',
               sub="Each weight is divided by their sum.", span=4, table=False)}
  {theme.panel("Index, 0 to 100", '<div class="chart chart--fill" id="c-momentum" role="img" aria-label="AI momentum index by provider"></div>',
               sub='<span id="mi-sub"></span>', span=8, pid="p-momentum", cls="panel--fill")}
  {theme.panel("Components", '<div id="mi-table"></div>',
               sub="Raw value and score (best = 100) for each component.", span=12, table=False,
               foot="Components correlate (capex buys frontier regions). Frontier price is the median 8x H100 node price per GPU-hour across each provider's full regions, host included; reach counts full regions only; breadth counts accelerator models, not installed capacity.")}
</section>
{theme.data_script("momentum-data", momentum_payload(raw, score))}"""

    html = theme.page(
        slug="outlook.html",
        title="Cloud Outlook: a twelve-quarter forecast with its assumptions",
        description=("A twelve-quarter revenue forecast you can refit, backtested and scored "
                     "against what happened, an AI momentum index you can re-weight, and a "
                     "market brief regenerated on every run."),
        headline="Twelve quarters ahead, with the assumptions on the page",
        lede=("A forecast is worth what its assumptions are worth, so they sit beside the lines "
              "they produce, and the model is scored against a naive baseline on quarters whose "
              "answer is known."),
        meta=f"Forecast, backtest and momentum index · rebuilt on every run",
        body=body, scripts=("report.js",),
    )
    theme.write("outlook.html", html)
    if cross:
        print(f"GCP-AWS fitted crossover: {cross}")


if __name__ == "__main__":
    build()
