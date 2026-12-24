"""Build docs/outlook.html — forecast, AI momentum index, and the auto-generated market pulse.

1. Revenue forecast: log-linear trend on the last 8 quarters per provider, 12-quarter horizon,
   with the least-squares prediction interval on the log scale (Student's t; it widens with
   distance because the fitted line is itself uncertain). Azure is Microsoft's directly
   disclosed Azure revenue (from FY27, restated to 2024Q3); the Intelligent Cloud segment it
   replaced ended in 2026Q2. The AWS-vs-Google-Cloud crossover quarter is solved from the
   fitted trends. The page lets the reader refit on 4, 6, 8 or 12 quarters (report.js runs
   the same fit). Assumption-laden by design and labelled as such: constant growth, no
   saturation, no competitive response. The page backtests it against two simpler forecasts
   (repeat the last quarter; grow it at the average rate), and freezes each published forecast
   in data/market_history/forecast_vintage_*.csv before new quarters are added, to score it
   against what happened.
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
from theme import attr, bi, yi_usd

MARKET_DIR = REPO_ROOT / "data" / "market_history"
NAMES = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
HORIZON = 12
FIT_WINDOW = 8
FIT_WINDOWS = [4, 6, 8, 12]
# Two-sided 95% points of Student's t, by degrees of freedom: quarters in the fit less two.
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
       9: 2.262, 10: 2.228}
SOLD_AS = ["ondemand", "spot", "reserved"]  # any way a cloud sells a GPU
FRONTIER = {"H100", "H200", "B200", "B300", "GB200", "MI300X"}
WEIGHTS = {"GPU breadth (models)": 0.20, "Frontier reach (regions)": 0.25,
           "Frontier price ($/GPU-hr, median)": 0.15,
           "Capex acceleration (YoY %)": 0.20,
           "Cloud revenue growth (YoY %)": 0.20}
# Each component's name and unit: (english, chinese). The English unit also tells report.js how
# to print a raw value ("$..." in dollars, "%..." as a signed percent).
COMPONENTS = {
    "GPU breadth (models)": (("GPU breadth", "GPU 廣度"), ("models", "型號數")),
    "Frontier reach (regions)": (("Frontier reach", "頂級 GPU 覆蓋"), ("regions", "區域數")),
    "Frontier price ($/GPU-hr, median)": (("Frontier price", "頂級 GPU 價格"),
                                          ("$ per GPU-hour", "美元/GPU 小時")),
    "Capex acceleration (YoY %)": (("Capex acceleration", "資本支出加速"), ("% YoY", "年增率 %")),
    "Cloud revenue growth (YoY %)": (("Cloud revenue growth", "雲端營收成長"), ("% YoY", "年增率 %")),
}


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
    t_mean = float(d["t"].mean())
    return {"a": intercept, "b": slope, "sigma": float(resid.std(ddof=2)), "n": len(d),
            "t_mean": t_mean, "sxx": float(((d["t"] - t_mean) ** 2).sum()),
            "last_t": int(d["t"].max()), "last_date": d["date"].max()}


def half_width(fit: dict, t):
    """Half the 95% prediction interval at quarter t, on the log scale. Until 2026-12-23 the page
    used 1.96 x the residual sd at every horizon, which leaves out the uncertainty of the fitted
    line: too narrow by a factor of 1.6 one quarter ahead and of 3 to 4 at twelve."""
    spread = 1 + 1 / fit["n"] + (np.asarray(t, dtype=float) - fit["t_mean"]) ** 2 / fit["sxx"]
    return T95[fit["n"] - 2] * fit["sigma"] * np.sqrt(spread)


def forecast_frame(fit: dict) -> pd.DataFrame:
    ts = np.arange(fit["last_t"] + 1, fit["last_t"] + 1 + HORIZON)
    dates = [fit["last_date"] + pd.DateOffset(months=3 * (i + 1)) for i in range(HORIZON)]
    point = np.exp(fit["a"] + fit["b"] * ts)
    band = half_width(fit, ts)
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
            "names": NAMES, "t95": T95, "series": series}


def drift(revenue: pd.Series, h: int) -> float:
    """The last quarter grown h quarters at the average rate of the quarters given."""
    logs = np.log(revenue.to_numpy(dtype=float))
    return float(np.exp(logs[-1] + h * (logs[-1] - logs[0]) / (len(logs) - 1)))


def backtest_rows(df: pd.DataFrame, window: int = FIT_WINDOW, folds: int = 6) -> list[dict]:
    """Rolling-origin backtest of the log-linear forecaster against two baselines, naive (the
    last value) and drift (the last value plus average growth), on quarters whose answer is
    known. Azure is excluded: its directly disclosed series has too few quarters for six
    rolling origins."""
    rows = []
    for provider in ("AWS", "GCP"):
        d = (df[df["provider"] == provider].dropna(subset=["revenue_musd"])
             .sort_values("t").reset_index(drop=True))
        for h in (1, 4):
            errors = {"model": [], "drift": [], "naive": []}
            for k in range(folds):
                end = len(d) - h - k
                train = d.iloc[end - window:end]
                actual = d.loc[end - 1 + h, "revenue_musd"]
                slope, intercept = np.polyfit(train["t"], np.log(train["revenue_musd"]), 1)
                for name, pred in (
                        ("model", np.exp(intercept + slope * (train["t"].iloc[-1] + h))),
                        ("drift", drift(train["revenue_musd"], h)),
                        ("naive", train["revenue_musd"].iloc[-1])):
                    errors[name].append(abs(pred - actual) / actual)
            rows.append({"provider": provider, "h": h,
                         **{name: np.mean(e) * 100 for name, e in errors.items()}})
    return rows


def ahead(h: int) -> str:
    return bi(f"{h} quarter{'s' if h != 1 else ''} ahead", f"往後 {h} 季")


FORECASTERS = {"model": bi("trend model", "趨勢模型"), "drift": bi("drift", "漂移預測"),
               "naive": bi("naive", "單純預測")}


def backtest(df: pd.DataFrame) -> str:
    """The backtest table and what it says, both from the same numbers."""
    rows = backtest_rows(df)
    table = theme.static_table(
        [(bi("Provider", "供應商"), False), (bi("Horizon", "預測期"), False),
         (bi("Trend model MAPE", "趨勢模型 MAPE"), True), (bi("Drift MAPE", "漂移預測 MAPE"), True),
         (bi("Naive MAPE", "單純預測 MAPE"), True), (bi("Best", "最佳"), False)],
        [[f'<span class="th-prov">{dot(r["provider"])}{NAMES[r["provider"]]}</span>',
          ahead(r["h"]), *(f"{r[k]:.1f}%" for k in FORECASTERS),
          FORECASTERS[min(FORECASTERS, key=lambda k: r[k])]] for r in rows],
        caption=bi("Rolling-origin backtest errors", "滾動起點回測誤差"))
    n = len(rows)
    over_naive = sum(r["model"] < r["naive"] for r in rows)
    over_drift = sum(r["model"] < r["drift"] for r in rows)
    if over_drift * 2 < n:
        verdict_en = (" So the simpler forecast has been the better one: a line through eight "
                      "quarters lags when growth has just picked up. Read the chart above as a "
                      "picture of the growth gap, not as the best forecast available.")
        verdict_zh = ("也就是說，比較簡單的方法反而比較準：成長剛加速時，穿過八季的直線會跟不上。上面的"
                      "圖適合用來看成長差距，不是目前能做到的最佳預測。")
    else:
        verdict_en = verdict_zh = ""
    return table + f"""<p class="small">{bi(f"""MAPE is the mean absolute percentage error over six
rolling origins. Naive repeats the last quarter; drift grows the last quarter at the average rate of
the same eight. The trend model beats naive in {over_naive} of these {n} tests and drift in
{over_drift} of {n}.{verdict_en}""",
f"""MAPE 是六個滾動起點的平均絕對百分比誤差。單純預測是沿用上一季；漂移預測是從上一季出發，按同樣八季的
平均成長率往前推。這 {n} 項測試中，趨勢模型勝過單純預測的有 {over_naive} 項，勝過漂移預測的有
{over_drift} 項。{verdict_zh}""")}</p>"""


def _class_latest(prices: pd.DataFrame) -> pd.DataFrame:
    return insights.latest_primary(classes.class_prices(prices, load_general()))


def momentum_index() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw component values and 0-100 scores per provider (best performer = 100)."""
    prices = load_history()
    latest = latest_by_provider(prices)
    sold = regions.primary(regions.annotate(latest[latest["price_type"].isin(SOLD_AS)]))
    node = _class_latest(prices)
    node = node[(node["class_id"] == "8x-h100") & (node["price_type"] == "ondemand")]

    fin = _fin()
    cap = pd.read_csv(MARKET_DIR / "quarterly_capex.csv").sort_values("quarter")
    cap_map = {"AWS": "amazon_capex_musd", "Azure": "microsoft_capex_musd",
               "GCP": "alphabet_capex_musd"}
    az_growth = pd.read_csv(MARKET_DIR / "azure_yoy_growth.csv")

    rows = {}
    for p in ("AWS", "Azure", "GCP"):
        d = sold[sold["provider"] == p]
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
    return {"providers": list(raw.index), "names": NAMES, "components": [
        {"key": f"c{i}", "label": COMPONENTS[col][0][0], "label_zh": COMPONENTS[col][0][1],
         "unit": COMPONENTS[col][1][0], "unit_zh": COMPONENTS[col][1][1],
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

    sold = regions.primary(regions.annotate(latest[latest["price_type"].isin(SOLD_AS)]))
    footprint = sold.groupby("provider")["region"].nunique()
    widest = footprint.idxmax()
    others = [f"{NAMES[p]} ${v:,.2f}" for p, v in h100.items() if p != cheapest]
    c, s, w = (f"{dot(p)}{NAMES[p]}" for p in (cheapest, best_spot, widest))
    items = [
        (bi("Training", "訓練"),
         bi(f"""<b>Bursty and price-sensitive:</b> {c} lists the cheapest 8x H100 node,
${h100[cheapest]:,.2f} per GPU-hour with the host included ({", ".join(others)}). {s}'s spot tier
has the deepest median discount on frontier GPUs, {disc[best_spot]:.0%} off on-demand, for jobs
that checkpoint well.""",
            f"""<b>短期集中、對價格敏感：</b>{c} 的 8x H100 節點牌價最便宜，含主機每 GPU 小時
${h100[cheapest]:,.2f}（其他：{"、".join(others)}）。{s} 的 Spot 在頂級 GPU 上的折扣中位數最深，
比隨需便宜 {disc[best_spot]:.0%}，適合能定期存檔（checkpoint）的工作。""")),
        (bi("Residency", "資料落地"),
         bi(f"""<b>Latency or data-residency bound:</b> {w} sells GPUs in the most full regions
({footprint[widest]}, edge zones not counted). China is the exception; see the
<a href="regional.html">regional page</a>.""",
            f"""<b>受延遲或資料落地限制：</b>{w} 販售 GPU 的正式區域最多（{footprint[widest]} 個，
不含邊緣區域）。中國是例外，請見<a href="regional.html">區域市場頁</a>。""")),
        (bi("Leverage", "議價"),
         bi("""<b>Negotiating:</b> the same machine lists at very different prices across regions
(see the <a href="index.html">premium strip</a>). If the workload can move, quote the cheapest
region's floor; list prices are ceilings at committed volume.""",
            """<b>議價：</b>同一台機器在不同區域的牌價差很多（見<a href="index.html">區域溢價圖</a>）。
如果工作負載搬得動，就拿最便宜區域的最低價去談；在承諾用量下，牌價只是上限。""")),
    ]
    return _brief(items)


def _brief(items: list[tuple[str, str]]) -> str:
    return '<ul class="brief">' + "".join(
        f'<li><span class="brief__key">{k}</span><span>{v}</span></li>' for k, v in items) + "</ul>"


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


# Microsoft redefined Intelligent Cloud in 2024Q3; the frozen Azure forecast used it from there on.
SEGMENT_FROM = {"Azure": "2024Q3"}


def refit_vintage(df: pd.DataFrame, provider: str, frozen: pd.DataFrame) -> dict | None:
    """The fit behind a frozen forecast, redone on the quarters it had, with those quarters'
    revenue. None when they no longer give the frozen numbers (too few quarters in `df`, or
    restated since), because then nothing can be said about that forecast's own band."""
    vintage = frozen["vintage"].iloc[0]
    d = df[(df["provider"] == provider) & (df["quarter"] <= vintage)
           & (df["quarter"] >= SEGMENT_FROM.get(provider, ""))]
    d = _quarters(d.dropna(subset=["revenue_musd"])[["quarter", "revenue_musd"]].copy())
    if len(d) < min(FIT_WINDOWS):
        return None
    fit = _fit(d)
    again = np.exp(fit["a"] + fit["b"] * (fit["last_t"] + frozen["h"].to_numpy()))
    if (np.abs(again / frozen["point_musd"].to_numpy() - 1) > 0.005).any():
        return None
    return {**fit, "revenue": d["revenue_musd"].tail(FIT_WINDOW)}


def scorecard(df: pd.DataFrame) -> str:
    """Score every frozen forecast vintage against the quarters reported since. Each vintage
    is scored on the basis it was fitted on (Azure: the Intelligent Cloud segment), on its band
    as published and on the band half_width gives the same fit."""
    actual = df.dropna(subset=["revenue_musd"]).set_index(["provider", "quarter"])["revenue_musd"]
    names = {"AWS": "AWS", "Azure": bi("Azure (Intelligent Cloud)", "Azure(Intelligent Cloud)"),
             "GCP": "Google Cloud"}
    out = []
    for path in sorted(MARKET_DIR.glob("forecast_vintage_*.csv")):
        v = pd.read_csv(path)
        refits = {p: refit_vintage(df, p, d) for p, d in v.groupby("provider")}
        rows = []
        for r in v.itertuples():
            a = actual.get((r.provider, r.quarter))
            if a is None:
                continue
            row = {"provider": r.provider, "quarter": r.quarter, "h": r.h,
                   "point": r.point_musd, "lo": r.lo95_musd, "hi": r.hi95_musd,
                   "actual": a, "err": (r.point_musd - a) / a * 100,
                   "naive": (r.naive_musd - a) / a * 100,
                   "inside": r.lo95_musd <= a <= r.hi95_musd, "drift": None}
            fit = refits[r.provider]
            if fit:
                half = float(half_width(fit, fit["last_t"] + r.h))
                row["lo2"], row["hi2"] = r.point_musd * np.exp(-half), r.point_musd * np.exp(half)
                row["inside2"] = row["lo2"] <= a <= row["hi2"]
                row["drift"] = (drift(fit["revenue"], r.h) - a) / a * 100
            rows.append(row)
        if not rows:
            continue
        n = len(rows)
        beat = sum(abs(x["err"]) < abs(x["naive"]) for x in rows)
        inside = sum(x["inside"] for x in rows)
        under = sum(x["err"] < 0 for x in rows)
        redone = all("inside2" in x for x in rows)
        vintage = v["vintage"].iloc[0]

        def band(x, lo, hi, en, zh):
            lo, hi = f"${x[lo] / 1000:,.1f}B", f"${x[hi] / 1000:,.1f}B"
            return f"<span class='sub'>{bi(f'{en} {lo} to {hi}', f'{zh} {lo} 至 {hi}')}</span>"

        def bands(x):
            if not redone:
                return band(x, "lo", "hi", "band", "區間")
            return (band(x, "lo", "hi", "band as published", "當時公布的區間")
                    + band(x, "lo2", "hi2", "band redone", "重算的區間"))

        def verdict(x):
            yes, no = bi("yes", "是"), bi("no", "否")
            first = yes if x["inside"] else no
            if not redone:
                return first
            again = bi("redone: yes", "重算：是") if x["inside2"] else bi("redone: no", "重算：否")
            return f"{first}<span class='sub'>{again}</span>"
        heads = [(bi("Provider", "供應商"), False), (bi("Quarter", "季度"), False),
                 (bi("Forecast (95% band)", "預測（95% 區間）"), True), (bi("Actual", "實際"), True),
                 (bi("Forecast error", "預測誤差"), True), (bi("Naive error", "單純預測誤差"), True),
                 (bi("In band", "落在區間內"), False)]
        if redone:
            heads.insert(5, (bi("Drift error", "漂移預測誤差"), True))
        table = theme.static_table(heads, [
            [f'<span class="th-prov">{dot(x["provider"])}{names[x["provider"]]}</span>',
             f"{x['quarter']} <span class='sub'>{ahead(x['h'])}</span>",
             f"${x['point'] / 1000:,.1f}B {bands(x)}",
             f"<b>${x['actual'] / 1000:,.1f}B</b>", f"{x['err']:+.1f}%",
             *([f"{x['drift']:+.1f}%"] if redone else []), f"{x['naive']:+.1f}%", verdict(x)]
            for x in rows],
            caption=bi(f"Forecast vintage {vintage} scored against actuals",
                       f"{vintage} 版預測與實際值的比對"))
        last_q = max(x["quarter"] for x in rows)
        missing = set(v["provider"]) - {x["provider"] for x in rows if x["quarter"] == last_q}
        azure_note = (" Azure is scored on fewer quarters: that forecast was fitted on the "
                      "Intelligent Cloud segment, which Microsoft stopped reporting after 2026Q2."
                      if "Azure" in missing else "")
        azure_zh = ("Azure 的比對季數較少：那份預測是以 Intelligent Cloud 部門配適的，而 Microsoft"
                    " 在 2026Q2 之後就不再報導這個部門。" if "Azure" in missing else "")
        again_en = again_zh = ""
        if redone:
            inside2 = sum(x["inside2"] for x in rows)
            closer = sum(abs(x["drift"]) < abs(x["err"]) for x in rows)
            again_en = (f" The band as published was also too narrow: it took in the scatter around "
                        f"the line but not the uncertainty of the line itself. Redone with both, as the "
                        f"chart above now is, it holds <b>{inside2} of {n}</b>. Drift, the last quarter "
                        f"grown at its average rate, was closer than the trend model in <b>{closer} of "
                        f"{n}</b>.")
            again_zh = (f"當時公布的區間也算得太窄：只計入線周圍的離散程度，沒有計入配適線本身的不確定性。"
                        f"兩者都計入後重算（上方圖表現在就是這樣算），落在區間內的是 <b>{n} 次中 "
                        f"{inside2} 次</b>。漂移預測（上一季按平均成長率往前推）則在 <b>{n} 次中有 "
                        f"{closer} 次</b>比趨勢模型更接近實際值。")
        # The English must stay word for word: tests/test_outlook.py reads it.
        callout = bi(f"""The trend model beat the naive last-value forecast in <b>{beat} of {n}</b>
checks, but the actual landed inside its 95% band in <b>{inside} of {n}</b>, and {under} of
{n} came in above the forecast: cloud growth accelerated past its own eight-quarter trend, and no
band around a fixed trend has room for the trend itself bending.{again_en}{azure_note}""",
                     f"""趨勢模型在 <b>{n} 次中有 {beat} 次</b>勝過「沿用上一季」的單純預測，但實際值落在
95% 區間內的是 <b>{n} 次中 {inside} 次</b>，而且 {n} 次中有 {under} 次高於預測：雲端成長加速，
超出了它自己八季的趨勢；只要趨勢假設是固定的，區間就容納不了趨勢本身轉彎。{again_zh}{azure_zh}""")
        out.append(f"""
<h3>{bi(f"How the {vintage} forecast did", f"{vintage} 預測的表現")}</h3>
<p>{bi(f"""The forecast this page showed until new quarters arrived, frozen before they were added
(<code>{path.name}</code>) and scored against what was reported.""",
f"""這是新季度資料進來前本頁顯示的預測，在加入新資料前先凍結（<code>{path.name}</code>），
再與實際公布的數字比對。""")}</p>
{table}
<p class="callout">{callout}</p>""")
    return "".join(out)


def pulse(df: pd.DataFrame, fits: dict) -> str:
    """The brief: like-for-like prices, the chained index, launches, data health, revenue,
    capex and the trend crossover, each one line, recomputed on every run."""
    prices = load_history()
    latest = latest_by_provider(prices)
    node = _class_latest(prices)
    node = node[(node["class_id"] == "8x-h100") & (node["price_type"] == "ondemand")]
    h100 = node.groupby("provider")["price_per_gpu"].min().sort_values()
    floors = " · ".join(f"{dot(p)}{NAMES[p]} <b>${v:,.2f}</b>" for p, v in h100.items())
    items = [("8x H100", bi(f"Cheapest node per GPU-hour, host included: {floors}.",
                            f"含主機的每 GPU 小時最低節點價：{floors}。"))]

    idx = insights.price_index(prices)
    last = idx.sort_values("week_of").groupby(["provider", "price_type"]).tail(1)
    moves_en, moves_zh = [], []
    for r in last.sort_values(["price_type", "provider"]).itertuples():
        if not (pd.notna(r.relative) and r.matched):
            continue
        name, step = f"{dot(r.provider)}{NAMES[r.provider]}", f"<b>{(r.relative - 1) * 100:+.1f}%</b>"
        changed, matched = f"{int(r.changed):,}", f"{int(r.matched):,}"
        spot = r.price_type == "spot"
        moves_en.append(f"{name} {'spot' if spot else 'on-demand'} {step} ({changed} of {matched} "
                        "prices changed)")
        moves_zh.append(f"{name} {'Spot' if spot else '隨需'} {step}（{matched} 筆中 {changed} 筆變動）")
    if moves_en:
        items.append((bi("Index", "指數"), bi(
            "Same SKU, same region, on the week before: " + "; ".join(moves_en)
            + '. <a href="trends.html">Chained index</a>.',
            "同 SKU、同區域，與前一週相比：" + "；".join(moves_zh)
            + '。<a href="trends.html">連鎖指數</a>。')))
    tl = insights.timeline(prices)
    if len(tl):
        newest = tl[tl["week_of"] == tl["week_of"].max()]
        launches = newest[newest["kind"].isin(["model launch", "region launch",
                                               "model reaches region"])]
        if len(launches):
            shown = [f"{NAMES[r.provider]} {theme.esc(r.subject)}" for r in launches.head(6).itertuples()]
            extra = len(launches) - 6
            week = newest["week_of"].iloc[0]
            items.append((bi("Launches", "上架"), bi(
                f"Week of {week}: " + "; ".join(shown) + (f" and {extra} more" if extra > 0 else "")
                + '. <a href="trends.html">Timeline</a>.',
                f"{week} 當週：" + "；".join(shown) + (f"，另有 {extra} 項" if extra > 0 else "")
                + '。<a href="trends.html">時間軸</a>。')))
    weeks = latest.groupby("provider")["week_of"].first()
    stale = weeks[weeks < weeks.max()]
    if len(stale):
        items.append((bi("Data", "資料"), bi(
            ", ".join(f"{NAMES[p]}'s prices are from the week of {w}: this week's fetch has not "
                      "succeeded yet" for p, w in stale.items()) + ".",
            "；".join(f"{NAMES[p]} 的價格停在 {w} 當週：本週的抓取還沒成功"
                     for p, w in stale.items()) + "。")))
    lr = latest_revenue(df)
    quarters = {q for q, _, _ in lr.values()}
    one_q = quarters.pop() if len(quarters) == 1 else None
    pace = lr["GCP"][2] / lr["AWS"][2] if lr["AWS"][2] > 0 else None
    revenue_en = " · ".join(f"{dot(p)}{NAMES[p]} <b>${v / 1000:,.1f}B</b> ({g:+.0f}% YoY)"
                            for p, (_, v, g) in lr.items())
    revenue_zh = " · ".join(f"{dot(p)}{NAMES[p]} <b>{yi_usd(v)}</b>（年增 {g:+.0f}%）"
                            for p, (_, v, g) in lr.items())
    items.append((bi("Revenue", "營收"), bi(
        f"{one_q or 'Latest quarter'}: {revenue_en}"
        + (f"; Google Cloud is growing {pace:.1f} times as fast as AWS" if pace else "") + ".",
        f"{one_q or '最新一季'}：{revenue_zh}"
        + (f"；Google Cloud 的成長速度是 AWS 的 {pace:.1f} 倍" if pace else "") + "。")))
    cap = pd.read_csv(MARKET_DIR / "quarterly_capex.csv").iloc[-1]
    cap_total = cap[["amazon_capex_musd", "microsoft_capex_musd", "alphabet_capex_musd"]].sum()
    items.append((bi("Capex", "資本支出"), bi(
        f"Amazon, Microsoft and Alphabet together spent <b>${cap_total / 1000:,.0f}B</b> in "
        f'{cap["quarter"]}. <a href="analysis.html">Capex chart</a>.',
        f"Amazon、Microsoft 與 Alphabet 在 {cap['quarter']} 合計支出 <b>{yi_usd(cap_total)}</b>。"
        '<a href="analysis.html">資本支出圖</a>。')))
    cross = crossover_quarter(fits)
    if cross:
        items.append((bi("Trend", "趨勢"), bi(
            f"If the last eight quarters' trends simply continued, Google Cloud's quarterly revenue "
            f"would pass AWS's around <b>{cross}</b>: an illustration of the growth gap, not a "
            "prediction.",
            f"如果最近八季的趨勢單純延續，Google Cloud 的單季營收會在 <b>{cross}</b> 前後超越 AWS："
            "這是用來說明成長差距，不是預測。")))
    return _brief(items)


def build() -> None:
    df = _fin()
    fits = fits_for(df)
    cross = crossover_quarter(fits)
    raw, score = momentum_index()
    lr = latest_revenue(df)
    # Where each cloud stands; the crossover lives with the forecast, whose window moves it.
    tiles = [theme.stat(bi(f"{NAMES[p]} revenue, {q}", f"{NAMES[p]} 營收，{q}"), f"${v / 1000:,.1f}B",
                        provider=p, sub=bi(f"{g:+.0f}% on a year before", f"年增 {g:+.0f}%"))
             for p, (q, v, g) in lr.items()]
    window_seg = ('<div class="filters filters--plain" role="group"'
                  + attr("aria-label", "Forecast settings", "預測設定") + '>'
                  f'<div class="field"><span class="field__label" id="fc-w-l">{bi("Quarters in the fit", "配適季數")}'
                  '</span><div class="seg" id="fc-window" role="group" aria-labelledby="fc-w-l">'
                  + "".join(f'<button type="button" data-value="{w}" aria-pressed='
                            f'"{str(w == FIT_WINDOW).lower()}">{w}</button>'
                            for w in FIT_WINDOWS) + "</div></div></div>")
    momentum = momentum_payload(raw, score)
    sliders = "".join(
        f'<div class="slider"><label for="mi-{c["key"]}">{bi(c["label"], c["label_zh"])}</label>'
        f'<input type="range" id="mi-{c["key"]}" data-key="{c["key"]}" min="0" max="50" step="5" '
        f'value="{c["weight"]}"><output for="mi-{c["key"]}" id="mi-{c["key"]}-out">'
        f'{c["weight"]}</output></div>'
        for c in momentum["components"])
    frontier = ", ".join(sorted(FRONTIER))
    frontier_zh = "、".join(sorted(FRONTIER))
    reset = bi("Reset weights", "重設權重")
    body = f"""<section class="bento"{attr("aria-label", "Headline figures", "重點數字")}>{theme.stats(tiles)}
  {theme.panel(bi("Market pulse", "市場快報"), pulse(df, fits),
               sub=bi("Rewritten from the data on every run.", "每次執行都依資料重新撰寫。"),
               span=7, table=False)}
  {theme.panel(bi("If you are buying GPU compute today", "如果你今天要買 GPU 運算"), buyers_guide(),
               sub=bi("Every number from the latest weekly snapshot.", "所有數字都來自最新一週的快照。"),
               span=5, table=False)}
</section>
<section class="doc" aria-labelledby="fc-h">
<h2 id="fc-h">{bi("Revenue outlook", "營收展望")}</h2>
<p>{bi("""A log-linear trend fitted on each provider's last quarters, projected twelve quarters ahead
with a 95% prediction interval. Pick the fit window: the trend, the band and the crossover quarter
are refitted in your browser.""",
"""以各供應商最近幾季配適的對數線性趨勢，往後推估十二季，並附 95% 預測區間。選擇配適的季數：趨勢、
區間與交會季度都會在你的瀏覽器裡重新配適。""")}</p>
</section>
{window_seg}
<section class="bento"{attr("aria-label", "Revenue forecast", "營收預測")}>
  {theme.stats([], sid="fc-stats")}
  {theme.panel(bi("Quarterly revenue and forecast", "每季營收與預測"),
               '<div class="chart chart--lg" id="c-forecast" role="img"'
               + attr("aria-label", "Quarterly revenue with a twelve-quarter forecast and 95% band per provider",
                      "各供應商的每季營收，附十二季預測與 95% 區間") + '></div>',
               sub='<span id="fc-sub"></span>', span=12, pid="p-forecast",
               foot=bi("Solid: reported. Dashed: the fitted trend. Shaded: its 95% prediction "
                       "interval, wider the further out because the fitted line is itself uncertain. "
                       "It assumes the trend holds.",
                       "實線：已公布。虛線：配適的趨勢。陰影：趨勢的 95% 預測區間；配適線本身也有不確定"
                       "性，所以越往後越寬。前提是趨勢不變。"))}
</section>
{theme.data_script("forecast-data", forecast_payload(df))}
<section class="doc" aria-labelledby="bt-h">
<p class="callout">{bi("""<b>Assumptions, stated plainly.</b> Constant growth, no saturation, no
competitive or macro response: useful for sizing the growth gap, not for betting. Azure is
Microsoft's directly disclosed Azure revenue (from fiscal 2027, restated to 2024Q3), so all three
are closer to like for like than the old segment allowed, though Google Cloud still includes
Workspace.""",
"""<b>先把假設講清楚。</b>成長率固定、不會飽和、沒有競爭或總體經濟的反應：適合用來估算成長差距，
不適合拿來下注。Azure 採用 Microsoft 直接揭露的 Azure 營收（自 2027 會計年度起，追溯重編至
2024Q3），所以三家比過去用部門資料時更接近同級比較，不過 Google Cloud 仍包含 Workspace。""")}</p>
<h3 id="bt-h">{bi("How good is this forecaster? A rolling-origin backtest", "這個預測方法有多準？滾動起點回測")}</h3>
<p>{bi("""Before trusting an extrapolation, test it on quarters whose answer is known: refit the model
at six past origins and score its out-of-sample errors against two simpler forecasts.""",
"""在相信外推之前，先拿已知答案的季度來測：在過去六個起點重新配適模型，再把樣本外誤差與兩種更簡單的
預測方法相比。""")}</p>
{backtest(df)}
{scorecard(df)}
<h2 id="mi-h">{bi("AI momentum index", "AI 動能指數")}</h2>
<p>{bi(f"""A composite built only from this project's own datasets: the weekly GPU price snapshots,
SEC-filed capex and segment revenue. Each component is scored against the best performer (100);
for frontier price, cheaper scores higher. Frontier set: {frontier}. The
weights are judgment calls, so they are yours to move.""",
f"""只用本專案自有資料集組成的綜合指數：每週 GPU 價格快照、SEC 申報的資本支出與部門營收。每個項目
都以表現最好的一家為 100 計分；頂級 GPU 價格則是越便宜分數越高。頂級 GPU 包含：{frontier_zh}。
權重是主觀判斷，所以交給你調整。""")}</p>
</section>
<section class="bento"{attr("aria-label", "AI momentum index", "AI 動能指數")}>
  {theme.panel(bi("Weights", "權重"), f'<div class="sliders sliders--stack">{sliders}</div><p class="field__row"><button type="button" class="btn" id="mi-reset">{reset}</button><span class="field__hint" id="mi-total"></span></p>',
               sub=bi("Each weight is divided by their sum.", "每個權重都會除以權重總和。"),
               span=4, table=False)}
  {theme.panel(bi("Index, 0 to 100", "指數，0 到 100"),
               '<div class="chart chart--fill" id="c-momentum" role="img"'
               + attr("aria-label", "AI momentum index by provider", "各供應商的 AI 動能指數") + '></div>',
               sub='<span id="mi-sub"></span>', span=8, pid="p-momentum", cls="panel--fill")}
  {theme.panel(bi("Components", "組成項目"), '<div id="mi-table"></div>',
               sub=bi("Raw value and score (best = 100) for each component.",
                      "各項目的原始值與分數（最佳 = 100）。"), span=12, table=False,
               foot=bi("Components correlate (capex buys frontier regions). Frontier price is the "
                       "median 8x H100 node price per GPU-hour across each provider's full regions, "
                       "host included; reach counts full regions only; breadth counts accelerator "
                       "models, not installed capacity, and Google's is a minimum because its TPUs "
                       "are not collected.",
                       "各項目彼此相關（資本支出會買下頂級 GPU 區域）。頂級 GPU 價格是各供應商正式區域"
                       "中 8x H100 節點每 GPU 小時價格的中位數，含主機；覆蓋只計正式區域；廣度計算的是"
                       "加速器型號數，不是實際裝機容量；Google 的 TPU 沒有收集，所以它的型號數是下限。"))}
</section>
{theme.data_script("momentum-data", momentum)}"""

    html = theme.page(
        slug="outlook.html",
        title=("Cloud Outlook: a twelve-quarter forecast with its assumptions",
               "雲端展望：附上假設的十二季預測"),
        description=("A twelve-quarter revenue forecast you can refit, backtested and scored "
                     "against what happened, an AI momentum index you can re-weight, and a "
                     "market brief regenerated on every run.",
                     "可自行重新配適的十二季營收預測，經過回測並與實際結果比對；可調整權重的 AI 動能"
                     "指數；以及每次執行都重新產生的市場快報。"),
        headline=bi("Twelve quarters ahead, with the assumptions on the page",
                    "往後十二季，假設全攤在頁面上"),
        lede=bi("A forecast is worth what its assumptions are worth, so they sit beside the lines "
                "they produce, and the model is scored against two simpler forecasts on quarters "
                "whose answer is known.",
                "預測的價值取決於它的假設，所以假設就放在它們產生的線旁邊；模型也會在已知答案的"
                "季度上，和兩種更簡單的方法比個高下。"),
        meta=bi("Forecast, backtest and momentum index · rebuilt on every run",
                "預測、回測與動能指數 · 每次執行都重建"),
        body=body, scripts=("report.js",),
    )
    theme.write("outlook.html", html)
    if cross:
        print(f"GCP-AWS fitted crossover: {cross}")


if __name__ == "__main__":
    build()
