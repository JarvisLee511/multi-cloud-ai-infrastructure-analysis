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

MARKET_DIR = REPO_ROOT / "data" / "market_history"
COLORS = theme.PROVIDER
LABELS = theme.PROVIDER_LABEL
NAMES = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
MSFT_BREAK = pd.Timestamp("2024-07-01")  # FY25 segment re-definition
EVENTS = [
    (pd.Timestamp("2020-03-01"), "COVID-19"),
    (pd.Timestamp("2022-11-30"), "ChatGPT"),
]
RANGES = [("", "All"), ("2020-01-01", "2020+"), ("2023-01-01", "2023+")]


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
    fig.update_layout(hovermode="x unified", meta={"xformat": "quarter", "xlabel": "Quarter"},
                      yaxis=dict(title=dict(text=ytitle), **yaxis))
    fig.update_xaxes(type="date", hoverformat="%Y Q%q", showgrid=False)
    return theme.add_events(fig, EVENTS)


def _provider_traces(fig, d: pd.DataFrame, ycol: str, provider: str, fmt: str):
    """One line per provider; Azure is split into solid/dashed at the 2024Q3 segment
    re-definition so the basis change is visible."""
    segments = [(d, "solid", LABELS[provider])]
    if provider == "Azure":
        segments = [(d[d["date"] < MSFT_BREAK], "solid", LABELS["Azure"]),
                    (d[d["date"] >= MSFT_BREAK], "dash", "Azure segment, FY25 basis")]
    for seg, dash, name in segments:
        fig.add_trace(go.Scatter(
            x=seg["date"], y=seg[ycol], name=name, legendgroup=provider, mode="lines",
            meta={"provider": provider}, line=dict(color=COLORS[provider], dash=dash, width=theme.LINE),
            hovertemplate=f"{name} <b>{fmt}</b><extra></extra>"))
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
        x=az["date"], y=az["azure_revenue_musd"] / 1000, name="Azure alone (disclosed from FY27)",
        legendgroup="Azure", mode="lines+markers", meta={"provider": "Azure"},
        line=dict(color=COLORS["Azure"], dash="dot", width=theme.LINE),
        marker=dict(color=COLORS["Azure"], **theme.MARKER),
        hovertemplate="Azure alone <b>$%{y:,.1f}B</b><extra></extra>"))
    return _style(fig, "revenue, $B per quarter", tickprefix="$", ticksuffix="B",
                  rangemode="tozero")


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
        x=az["date"], y=az["azure_yoy_growth_pct"], name="Azure, as disclosed",
        mode="lines", meta={"provider": "Azure"},
        line=dict(color=COLORS["Azure"], width=theme.LINE),
        hovertemplate="Azure <b>%{y:.0f}%</b><extra></extra>"))
    return _style(fig, "growth, year over year", ticksuffix="%")


def fig_margin(df: pd.DataFrame):
    fig = go.Figure()
    for provider in ("AWS", "Azure", "GCP"):
        d = df[(df["provider"] == provider)
               & df["operating_income_musd"].notna()
               & df["revenue_musd"].notna()].copy()
        d["margin"] = d["operating_income_musd"] / d["revenue_musd"] * 100
        _provider_traces(fig, d, "margin", provider, "%{y:.0f}%")
    fig.add_hline(y=0, line=dict(color=theme.TOK["axis"], width=1))
    return _style(fig, "operating margin", ticksuffix="%")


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
                x=s["date"], y=s["share_pct"], name=f"{NAMES[provider]}, {firm}",
                legendgroup=provider, mode="lines+markers", connectgaps=True,
                meta={"provider": provider},
                line=dict(color=COLORS[provider], dash=dash, width=theme.LINE),
                marker=dict(color=COLORS[provider], **theme.MARKER),
                hovertemplate=f"{NAMES[provider]}, {firm} <b>%{{y:.0f}}%</b><extra></extra>"))
    return _style(fig, "share of worldwide cloud infrastructure", ticksuffix="%", rangemode="tozero")


def kpis(df: pd.DataFrame) -> str:
    """Latest-quarter revenue and growth per provider, and which grew fastest."""
    latest_q = df["quarter"].max()
    az = _azure_revenue().rename(columns={"azure_revenue_musd": "revenue_musd"})
    out = {}
    for provider in ("AWS", "Azure", "GCP"):
        d = df[df["provider"] == provider].sort_values("date")
        basis = LABELS[provider]
        if provider == "Azure" and d[d["quarter"] == latest_q].empty:
            d, basis = az, "Azure alone, as disclosed"  # the segment ended in 2026Q2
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
        tiles.append(theme.stat(f"Fastest growth, {latest_q}", f"{growing[top]:+.0f}%",
                                unit=" YoY", sub=f"{NAMES[top]}, revenue against the same quarter "
                                                 "a year before", hero=True))
    for p, (rev, yoy, basis) in out.items():
        tiles.append(theme.stat(f"{NAMES[p]}, {latest_q}", f"${rev / 1000:,.1f}B", provider=p,
                                sub=(f"{yoy:+.0f}% YoY · " if yoy is not None else "") + basis))
    return theme.stats(tiles)


def build() -> None:
    df = _load()
    share = fig_share()
    panes = [
        kpis(df),
        theme.figure_panel(
            fig_revenue(df), title="Quarterly cloud revenue", span=12, size="lg",
            sub="USD billions per quarter from SEC filings. Dashed Azure is the re-defined "
                "segment; dotted is Azure alone, disclosed from fiscal 2027.",
            label="Quarterly cloud revenue of AWS, Azure and Google Cloud since 2016"),
        theme.figure_panel(
            fig_growth(df), title="Revenue growth, year over year", span=6,
            sub="AWS and Google Cloud computed from revenue; Azure as Microsoft discloses it.",
            label="Year-over-year revenue growth by provider"),
        theme.figure_panel(
            fig_margin(df), title="Operating margin", span=6,
            sub="Operating income over revenue. Google Cloud climbed from deep loss to profit.",
            label="Operating margin by provider"),
    ]
    if share is not None:
        panes.append(theme.figure_panel(
            share, title="Worldwide market share, analyst estimates", span=12,
            sub="Solid lines are Synergy, dotted are Canalys; the two firms measure differently "
                "and are never mixed.",
            label="Worldwide cloud infrastructure market share estimates by provider"))
    body = (theme.page_filter(RANGES) + '<section class="bento" aria-label="Cloud market history">'
            + "".join(panes) + "</section>" + f"""
<section class="notes" aria-label="Comparability and sources">
<div class="note"><h2>What is and is not comparable</h2>
<p>AWS is a clean reportable segment, unchanged since 2015. <b>The solid and dashed Azure lines
are Microsoft's Intelligent Cloud segment</b>, a proxy that also holds server products and
enterprise services: the dashed part marks the FY25 re-definition at 2024Q3, which is not
comparable with the solid part, and the segment ends in 2026Q2, when Microsoft re-organized its
segments. From fiscal 2027 Microsoft discloses <b>Azure revenue itself</b>, restated back to
2024Q3: the dotted line, kept separate rather than spliced onto the segment. The growth chart
uses Microsoft's own disclosed Azure growth rate throughout.</p></div>
<div class="note"><h2>Sources</h2>
<p>Google Cloud includes Workspace; its quarterly disclosure begins 2018Q4 and operating income
2019Q4, with the April 2023 recast applied to 2022. Market share is an analyst estimate from
Synergy and Canalys press releases, not a filing.
<a href="{theme.REPO}/blob/main/data/market_history/README.md">Every row in the dataset carries
its own source URL</a>.</p></div>
</section>""")

    html = theme.page(
        slug="market.html",
        title="Cloud Market History 2016–2026: AWS, Azure and Google Cloud",
        description=("Ten years of cloud revenue, growth, operating margin and market share, "
                     "compiled quarter by quarter from SEC filings, with every comparability "
                     "caveat stated on the chart it applies to."),
        headline="Ten years of cloud revenue, quarter by quarter",
        lede=("Compiled row by row from the filings rather than a vendor deck. Where a number is "
              "an analyst estimate or a re-defined segment, the chart says so."),
        meta=f"SEC filings and analyst press releases · 2016Q1 to {df['quarter'].max()}",
        body=body,
    )
    theme.write("market.html", html)


if __name__ == "__main__":
    build()
