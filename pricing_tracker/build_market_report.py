"""Build docs/market.html — ten years of cloud market history (2016–2026).

Sources: data/market_history/*.csv (SEC filings row-by-row + analyst press
releases). The chart annotations carry the comparability caveats: Azure rows in
quarterly_financials.csv are Microsoft's Intelligent Cloud segment (a proxy),
re-defined at 2024Q3 and discontinued after 2026Q2. From fiscal 2027 Microsoft
discloses Azure revenue itself, restated back to 2024Q3 (azure_revenue.csv); that
is drawn as its own line rather than spliced onto the segment.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from common import REPO_ROOT
import theme
from theme import attr, bi, tr

MARKET_DIR = REPO_ROOT / "data" / "market_history"
COLORS = theme.PROVIDER
LABELS = theme.PROVIDER_LABEL
NAMES = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
MSFT_BREAK = pd.Timestamp("2024-07-01")  # FY25 segment re-definition
EVENTS = [
    (pd.Timestamp("2020-03-01"), "COVID-19"),
    (pd.Timestamp("2022-11-30"), "ChatGPT"),
]
RANGES = [("", bi("All", "全部")), ("2020-01-01", "2020+"), ("2023-01-01", "2023+")]
# The trace name is translated with the figure, so hover text names it through fullData.
NAMED = "%{fullData.name} "


def _load() -> pd.DataFrame:
    df = pd.read_csv(MARKET_DIR / "quarterly_financials.csv")
    df["date"] = pd.PeriodIndex(df["quarter"], freq="Q").to_timestamp()
    return df.sort_values(["provider", "date"])


def _azure_revenue() -> pd.DataFrame:
    """Azure alone, as Microsoft has disclosed it since fiscal 2027 (restated to 2024Q3)."""
    az = pd.read_csv(MARKET_DIR / "azure_revenue.csv")
    az["date"] = pd.PeriodIndex(az["quarter"], freq="Q").to_timestamp()
    return az.sort_values("date")


def _style(fig, ytitle: str, **yaxis):
    """Shared layout: quarterly dates, unified hover, events, one y-axis title."""
    fig.update_layout(hovermode="x unified",
                      meta={"xformat": "quarter", "xlabel": tr("Quarter", "季度")},
                      yaxis=dict(title=dict(text=ytitle), **yaxis))
    fig.update_xaxes(type="date", hoverformat="%Y Q%q", showgrid=False)
    return theme.add_events(fig, EVENTS)


def _provider_traces(fig, d: pd.DataFrame, ycol: str, provider: str, fmt: str):
    """One line per provider; Azure is split into solid/dashed at the 2024Q3 segment
    re-definition so the basis change is visible."""
    segments = [(d, "solid", LABELS[provider])]
    if provider == "Azure":
        segments = [(d[d["date"] < MSFT_BREAK], "solid", LABELS["Azure"]),
                    (d[d["date"] >= MSFT_BREAK], "dash",
                     tr("Azure segment, FY25 basis", "Azure 部門（FY25 口徑）"))]
    for seg, dash, name in segments:
        fig.add_trace(go.Scatter(
            x=seg["date"], y=seg[ycol], name=name, legendgroup=provider, mode="lines",
            meta={"provider": provider}, line=dict(color=COLORS[provider], dash=dash, width=theme.LINE),
            hovertemplate=f"{NAMED}<b>{fmt}</b><extra></extra>"))
    return fig


def fig_revenue(df: pd.DataFrame):
    """Quarterly revenue in $B (the filings report $M; billions read faster on an axis)."""
    fig = go.Figure()
    for provider in ("AWS", "Azure", "GCP"):
        d = df[(df["provider"] == provider) & df["revenue_musd"].notna()].copy()
        d["revenue_busd"] = d["revenue_musd"] / 1000
        _provider_traces(fig, d, "revenue_busd", provider, "$%{y:,.1f}B")
    az = _azure_revenue()
    fig.add_trace(go.Scatter(
        x=az["date"], y=az["azure_revenue_musd"] / 1000,
        name=tr("Azure alone (disclosed from FY27)", "Azure 本身（FY27 起揭露）"),
        legendgroup="Azure", mode="lines+markers", meta={"provider": "Azure"},
        line=dict(color=COLORS["Azure"], dash="dot", width=theme.LINE),
        marker=dict(color=COLORS["Azure"], **theme.MARKER),
        hovertemplate=NAMED + "<b>$%{y:,.1f}B</b><extra></extra>"))
    return _style(fig, tr("revenue, $B per quarter", "每季營收（十億美元）"), tickprefix="$",
                  ticksuffix="B", rangemode="tozero")


def fig_growth(df: pd.DataFrame):
    fig = go.Figure()
    for provider in ("AWS", "GCP"):
        d = df[(df["provider"] == provider) & df["revenue_musd"].notna()].copy()
        d["yoy"] = d["revenue_musd"].pct_change(4) * 100
        d = d.dropna(subset=["yoy"])
        fig.add_trace(go.Scatter(
            x=d["date"], y=d["yoy"], name=NAMES[provider], mode="lines",
            meta={"provider": provider}, line=dict(color=COLORS[provider], width=theme.LINE),
            hovertemplate=NAMES[provider] + " <b>%{y:.0f}%</b><extra></extra>"))
    az = pd.read_csv(MARKET_DIR / "azure_yoy_growth.csv")
    az["date"] = pd.PeriodIndex(az["quarter"], freq="Q").to_timestamp()
    fig.add_trace(go.Scatter(
        x=az["date"], y=az["azure_yoy_growth_pct"],
        name=tr("Azure, as disclosed", "Azure（依揭露數字）"),
        mode="lines", meta={"provider": "Azure"},
        line=dict(color=COLORS["Azure"], width=theme.LINE),
        hovertemplate="Azure <b>%{y:.0f}%</b><extra></extra>"))
    return _style(fig, tr("growth, year over year", "年增率"), ticksuffix="%")


def fig_margin(df: pd.DataFrame):
    fig = go.Figure()
    for provider in ("AWS", "Azure", "GCP"):
        d = df[(df["provider"] == provider)
               & df["operating_income_musd"].notna()
               & df["revenue_musd"].notna()].copy()
        d["margin"] = d["operating_income_musd"] / d["revenue_musd"] * 100
        _provider_traces(fig, d, "margin", provider, "%{y:.0f}%")
    fig.add_hline(y=0, line=dict(color=theme.TOK["axis"], width=1))
    return _style(fig, tr("operating margin", "營業利益率"), ticksuffix="%")


def fig_share():
    path = MARKET_DIR / "market_share.csv"
    if not path.exists():
        return None
    share = pd.read_csv(path)
    share["date"] = pd.PeriodIndex(share["quarter"], freq="Q").to_timestamp()
    fig = go.Figure()
    for firm, dash in (("Synergy", "solid"), ("Canalys", "dot")):
        d = share[share["firm"] == firm].sort_values("date")
        for provider in ("AWS", "Azure", "GCP"):
            s = d[d["provider"] == provider]
            if s.empty:
                continue
            fig.add_trace(go.Scatter(
                x=s["date"], y=s["share_pct"],
                name=tr(f"{NAMES[provider]}, {firm}", f"{NAMES[provider]}（{firm}）"),
                legendgroup=provider, mode="lines+markers", connectgaps=True,
                meta={"provider": provider},
                line=dict(color=COLORS[provider], dash=dash, width=theme.LINE),
                marker=dict(color=COLORS[provider], **theme.MARKER),
                hovertemplate=NAMED + "<b>%{y:.0f}%</b><extra></extra>"))
    return _style(fig, tr("share of worldwide cloud infrastructure", "全球雲端基礎設施市占率"),
                  ticksuffix="%", rangemode="tozero")


def kpis(df: pd.DataFrame) -> str:
    """Latest-quarter revenue and growth per provider, and which grew fastest."""
    latest_q = df["quarter"].max()
    az = _azure_revenue().rename(columns={"azure_revenue_musd": "revenue_musd"})
    out = {}
    for provider in ("AWS", "Azure", "GCP"):
        d = df[df["provider"] == provider].sort_values("date")
        basis = LABELS[provider]
        if provider == "Azure" and d[d["quarter"] == latest_q].empty:
            d, basis = az, tr("Azure alone, as disclosed", "Azure 本身（依揭露數字）")  # segment ended 2026Q2
        now = d[d["quarter"] == latest_q]
        if now.empty:
            continue
        rev = float(now["revenue_musd"].iloc[0])
        prior = d[d["date"] == now["date"].iloc[0] - pd.DateOffset(years=1)]
        yoy = (rev / float(prior["revenue_musd"].iloc[0]) - 1) * 100 if not prior.empty else None
        out[provider] = (rev, yoy, basis)
    tiles = []
    growing = {p: v[1] for p, v in out.items() if v[1] is not None}
    if growing:
        top = max(growing, key=lambda p: growing[p])
        tiles.append(theme.stat(
            bi(f"Fastest growth, {latest_q}", f"年增率最高，{latest_q}"), f"{growing[top]:+.0f}%",
            unit=bi(" YoY", ""), hero=True,
            sub=bi(f"{NAMES[top]}, revenue against the same quarter a year before",
                   f"{NAMES[top]}，營收與去年同季相比")))
    for p, (rev, yoy, basis) in out.items():
        tiles.append(theme.stat(
            bi(f"{NAMES[p]}, {latest_q}", f"{NAMES[p]},{latest_q}"), f"${rev / 1000:,.1f}B",
            provider=p,
            sub=bi((f"{yoy:+.0f}% YoY · " if yoy is not None else "") + basis,
                   (f"年增 {yoy:+.0f}% · " if yoy is not None else "") + theme.zh_of(basis))))
    return theme.stats(tiles)


def build() -> None:
    df = _load()
    share = fig_share()
    panes = [
        kpis(df),
        theme.figure_panel(
            fig_revenue(df), title=bi("Quarterly cloud revenue", "每季雲端營收"), span=12, size="lg",
            sub=bi("USD billions per quarter from SEC filings. Dashed Azure is the re-defined "
                   "segment; dotted is Azure alone, disclosed from fiscal 2027.",
                   "取自 SEC 申報文件，單位為十億美元/季。Azure 的虛線是重新定義後的部門；"
                   "點線是 2027 會計年度起揭露的 Azure 本身。"),
            label=("Quarterly cloud revenue of AWS, Azure and Google Cloud since 2016",
                   "2016 年以來 AWS、Azure 與 Google Cloud 的每季雲端營收")),
        theme.figure_panel(
            fig_growth(df), title=bi("Revenue growth, year over year", "營收年增率"), span=6,
            sub=bi("AWS and Google Cloud computed from revenue; Azure as Microsoft discloses it.",
                   "AWS 與 Google Cloud 由營收計算；Azure 採用 Microsoft 揭露的數字。"),
            label=("Year-over-year revenue growth by provider", "各供應商的營收年增率")),
        theme.figure_panel(
            fig_margin(df), title=bi("Operating margin", "營業利益率"), span=6,
            sub=bi("Operating income over revenue. Google Cloud climbed from deep loss to profit.",
                   "營業利益除以營收。Google Cloud 從大幅虧損爬升到獲利。"),
            label=("Operating margin by provider", "各供應商的營業利益率")),
    ]
    if share is not None:
        panes.append(theme.figure_panel(
            share, title=bi("Worldwide market share, analyst estimates", "全球市占率（研調機構估計）"),
            span=12,
            sub=bi("Solid lines are Synergy, dotted are Canalys; the two firms measure differently "
                   "and are never mixed.",
                   "實線是 Synergy，點線是 Canalys；兩家的衡量方式不同，從不混用。"),
            label=("Worldwide cloud infrastructure market share estimates by provider",
                   "各供應商的全球雲端基礎設施市占率估計")))
    readme = f"{theme.REPO}/blob/main/data/market_history/README.md"
    body = (theme.page_filter(RANGES)
            + f'<section class="bento"{attr("aria-label", "Cloud market history", "雲端市場歷史")}>'
            + "".join(panes) + "</section>" + f"""
<section class="notes"{attr("aria-label", "Comparability and sources", "可比性與資料來源")}>
<div class="note"><h2>{bi("What is and is not comparable", "哪些可以比、哪些不行")}</h2>
<p>{bi("""AWS is a clean reportable segment, unchanged since 2015. <b>The solid and dashed Azure lines
are Microsoft's Intelligent Cloud segment</b>, a proxy that also holds server products and
enterprise services: the dashed part marks the FY25 re-definition at 2024Q3, which is not
comparable with the solid part, and the segment ends in 2026Q2, when Microsoft re-organized its
segments. From fiscal 2027 Microsoft discloses <b>Azure revenue itself</b>, restated back to
2024Q3: the dotted line, kept separate rather than spliced onto the segment. The growth chart
uses Microsoft's own disclosed Azure growth rate throughout.""",
"""AWS 是乾淨的應報導部門，自 2015 年以來沒有變動。<b>Azure 的實線與虛線是 Microsoft 的
Intelligent Cloud 部門</b>，這是代理指標，裡面還包含伺服器產品與企業服務：虛線標示 2024Q3 的
FY25 重新定義，不能和實線直接比較；這個部門在 2026Q2 Microsoft 重組部門時結束。自 2027
會計年度起，Microsoft 直接揭露 <b>Azure 本身的營收</b>，並追溯重編至 2024Q3，也就是點線；
它單獨畫出，沒有接在部門資料後面。成長率圖全程採用 Microsoft 自己揭露的 Azure 成長率。""")}</p></div>
<div class="note"><h2>{bi("Sources", "資料來源")}</h2>
<p>{bi(f"""Google Cloud includes Workspace; its quarterly disclosure begins 2018Q4 and operating income
2019Q4, with the April 2023 recast applied to 2022. Market share is an analyst estimate from
Synergy and Canalys press releases, not a filing.
<a href="{readme}">Every row in the dataset carries its own source URL</a>.""",
f"""Google Cloud 包含 Workspace；它的季度揭露從 2018Q4 開始，營業利益從 2019Q4 開始，
2022 年已套用 2023 年 4 月的重編。市占率是 Synergy 與 Canalys 新聞稿中的研調機構估計，
不是申報文件。<a href="{readme}">資料集的每一列都附有自己的來源網址</a>。""")}</p></div>
</section>""")

    last_q = df["quarter"].max()
    html = theme.page(
        slug="market.html",
        title=("Cloud Market History 2016–2026: AWS, Azure and Google Cloud",
               "雲端市場歷史 2016–2026：AWS、Azure 與 Google Cloud"),
        description=("Ten years of cloud revenue, growth, operating margin and market share, "
                     "compiled quarter by quarter from SEC filings, with every comparability "
                     "caveat stated on the chart it applies to.",
                     "十年的雲端營收、成長率、營業利益率與市占率，逐季整理自 SEC 申報文件，"
                     "每一項可比性的注意事項都標在對應的圖上。"),
        headline=bi("Ten years of cloud revenue, quarter by quarter", "十年雲端營收，逐季呈現"),
        lede=bi("Compiled row by row from the filings rather than a vendor deck. Where a number is "
                "an analyst estimate or a re-defined segment, the chart says so.",
                "逐列整理自申報文件，而不是廠商簡報。凡是研調機構的估計或重新定義過的部門，"
                "圖上都會註明。"),
        meta=bi(f"SEC filings and analyst press releases · 2016Q1 to {last_q}",
                f"SEC 申報文件與研調機構新聞稿 · 2016Q1 至 {last_q}"),
        body=body,
    )
    theme.write("market.html", html)


if __name__ == "__main__":
    build()
