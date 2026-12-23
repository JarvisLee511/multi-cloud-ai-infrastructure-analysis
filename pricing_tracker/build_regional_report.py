"""Build docs/regional.html — who wins where, and why.

Three independent regional lenses, each with its own data source:
1. Developer adoption by world region and country (Stack Overflow survey microdata,
   derived by prepare_so_adoption.py), a demand-side proxy, one survey year at a time.
2. Analyst regional share series (Canalys China, Synergy Europe) compiled from public
   press releases — data/regional/analyst_regional_share.csv.
3. The narrative: why China is closed, why Europe consolidated to the big three, why
   everywhere else looks the same — each claim tied to its source.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from common import REPO_ROOT
import theme

REG_DIR = REPO_ROOT / "data" / "regional"
COLORS = theme.PROVIDER
NAMES = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
PCT = {"AWS": "aws_pct", "Azure": "azure_pct", "GCP": "gcp_pct"}
TOK = theme.TOK
# China: the validated secondary order (magenta, yellow, violet, red), and a neutral for the
# bucket that holds AWS and Azure.
CN_COLORS = {"Baidu AI Cloud": TOK["s4"], "Alibaba Cloud": TOK["s5"], "Tencent Cloud": TOK["s6"],
             "Huawei Cloud": TOK["s7"]}
CN_OTHER = TOK["ink2"]
COUNTRY = {"United States of America": "United States",
           "United Kingdom of Great Britain and Northern Ireland": "United Kingdom"}


def _period_date(p: str) -> pd.Timestamp:
    if p.startswith("FY"):
        return pd.Timestamp(f"{p[2:]}-07-01")
    if "H1" in p:
        return pd.Timestamp(f"{p[:4]}-04-01")
    if "H2" in p:
        return pd.Timestamp(f"{p[:4]}-10-01")
    return pd.PeriodIndex([p], freq="Q").to_timestamp()[0]


def _bars(fig, d: pd.DataFrame, cat: str, year: int, horizontal: bool = False):
    """One bar trace per provider for one survey year; the year filter shows one year."""
    for p in ("AWS", "Azure", "GCP"):
        vals, cats = d[PCT[p]], d[cat]
        fig.add_trace(go.Bar(
            x=vals if horizontal else cats, y=cats if horizontal else vals,
            orientation="h" if horizontal else "v", name=NAMES[p],
            meta={"provider": p, "year": str(year)}, legendgroup=p,
            marker=dict(color=COLORS[p], cornerradius=4),
            customdata=d[["respondents"]],
            hovertemplate=(NAMES[p] + " <b>%{" + ("x" if horizontal else "y") + ":.1f}%</b> of "
                           "%{customdata[0]:,} respondents<extra>%{"
                           + ("y" if horizontal else "x") + "}</extra>")))


def fig_region_adoption(so: pd.DataFrame):
    latest = so[so["year"] == so["year"].max()]
    order = latest.sort_values("respondents", ascending=False)["region"].tolist()
    fig = go.Figure()
    for year, d in so.groupby("year"):
        _bars(fig, d.set_index("region").reindex(order).reset_index(), "region", int(year))
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08, hovermode="closest",
                      meta={"xlabel": "Region"},
                      yaxis=dict(title=dict(text="developers who used it"), ticksuffix="%",
                                 rangemode="tozero"))
    fig.update_xaxes(showgrid=False, categoryorder="array", categoryarray=order)
    return fig


def fig_country_adoption(so_c: pd.DataFrame):
    so_c = so_c.assign(country=so_c["country"].replace(COUNTRY))
    latest = so_c[so_c["year"] == so_c["year"].max()]
    top = latest.sort_values("respondents", ascending=False).head(15)["country"].tolist()
    fig = go.Figure()
    for year, d in so_c.groupby("year"):
        d = d[d["country"].isin(top)].set_index("country").reindex(top).dropna(subset=["respondents"])
        _bars(fig, d.reset_index(), "country", int(year), horizontal=True)
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.05, hovermode="closest",
                      meta={"xlabel": "Country"},
                      xaxis=dict(title=dict(text="developers who used it"), ticksuffix="%",
                                 rangemode="tozero"))
    # Reversed, so the largest country is on top and, inside each country, the bars run
    # AWS, Azure, Google Cloud from the top, in legend order.
    fig.update_yaxes(showgrid=False, categoryorder="array", categoryarray=top,
                     autorange="reversed")
    return fig


def _analyst() -> pd.DataFrame:
    d = pd.read_csv(REG_DIR / "analyst_regional_share.csv")
    d["date"] = d["period"].map(_period_date)
    return d


def fig_china(analyst: pd.DataFrame):
    d = analyst[(analyst["region"] == "China") & (analyst["firm"] == "Canalys")]
    fig = go.Figure()
    order = sorted(d["provider"].unique(), key=lambda p: (p not in CN_COLORS, p))
    for provider in order:
        seg = d[d["provider"] == provider].sort_values("date")
        color = CN_COLORS.get(provider, CN_OTHER)
        fig.add_trace(go.Scatter(
            x=seg["date"], y=seg["share_pct"], name=provider, mode="lines+markers",
            line=dict(color=color, width=theme.LINE, dash="solid" if provider in CN_COLORS else "dash"),
            marker=dict(color=color, **theme.MARKER),
            hovertemplate=provider + " <b>%{y:.0f}%</b><extra></extra>"))
    fig.update_layout(hovermode="x unified", meta={"xformat": "quarter", "xlabel": "Quarter"},
                      yaxis=dict(title=dict(text="share of mainland China"), ticksuffix="%",
                                 rangemode="tozero"))
    fig.update_xaxes(type="date", hoverformat="%Y Q%q", showgrid=False)
    return fig


def fig_europe(analyst: pd.DataFrame):
    d = analyst[analyst["region"] == "Europe"].sort_values("date")
    fig = go.Figure()
    styles = {"Amazon+Microsoft+Google combined": (TOK["ink2"], "solid", "Amazon, Microsoft and Google"),
              "European providers combined": (TOK["s4"], "dash", "European providers")}
    for provider, (color, dash, name) in styles.items():
        seg = d[d["provider"] == provider]
        fig.add_trace(go.Scatter(
            x=seg["date"], y=seg["share_pct"], name=name, mode="lines+markers", connectgaps=True,
            line=dict(color=color, dash=dash, width=theme.LINE),
            marker=dict(color=color, **theme.MARKER),
            hovertemplate=name + " <b>%{y:.0f}%</b><extra></extra>"))
    fig.update_layout(hovermode="x unified", meta={"xlabel": "Period"},
                      yaxis=dict(title=dict(text="share of the European market"), ticksuffix="%",
                                 rangemode="tozero"))
    fig.update_xaxes(type="date", hoverformat="%Y", showgrid=False)
    return fig


def kpis(so: pd.DataFrame) -> str:
    """Respondent-weighted adoption, one row of tiles per survey year; the year filter shows
    the row for the year it shows in the charts."""
    rows = []
    latest = int(so["year"].max())
    for year in sorted(so["year"].unique(), reverse=True):
        d = so[so["year"] == year]
        n = int(d["respondents"].sum())
        tiles = [theme.stat(f"Developers surveyed, {year}", f"{n:,}", hero=True,
                            sub=f"Stack Overflow survey, {len(d)} world regions")]
        for p in ("AWS", "Azure", "GCP"):
            share = float((d[PCT[p]] * d["respondents"]).sum() / n)
            tiles.append(theme.stat(f"{NAMES[p]}, {year}", f"{share:.0f}%", provider=p,
                                    sub="of respondents used it, weighted across regions"))
        rows.append(theme.stats(tiles, when=f"year={year}", hidden=int(year) != latest))
    return "".join(rows)


WHY = """
<section class="doc" aria-labelledby="why-h">
<h2 id="why-h">Why the map looks like this</h2>
<ul>
<li><b>China is structurally closed, not just competitive.</b> Synergy (2024): "western cloud
providers are severely restricted from competing in the Chinese market": all top-ten providers in
China are Chinese, and foreign clouds operate through local partnerships, which left AWS and Azure
inside a roughly 20% "others" bucket (Canalys 2021) and AWS fifth in IaaS with 8.1% (IDC 2023).
(<a href="https://www.srgresearch.com/articles/cloud-is-a-global-market-apart-from-china">Synergy</a>,
<a href="https://www.theregister.com/2021/12/09/china_cloud_market/">Canalys via The Register</a>,
<a href="https://kr-asia.com/alibaba-cloud-is-accelerating-its-reform-to-achieve-profitability-this-year">IDC via KrASIA</a>)</li>
<li><b>Europe lost share through scale, not regulation.</b> European providers tripled revenue from
2017 to 2024, but their home-market share fell from 29% to 15% because the market grew about six
times and the US big three now invest "~€10 billion every quarter" in European capex: "a game of
scale… no European companies have come close" (Synergy's John Dinsdale). Survivors (SAP and
Deutsche Telekom at 2% each, OVHcloud, Orange) settled into sovereignty and niche roles.
(<a href="https://www.srgresearch.com/articles/european-cloud-providers-local-market-share-now-holds-steady-at-15">Synergy 2025</a>)</li>
<li><b>Outside China, the market is strikingly uniform.</b> The big three hold the same ranking in
the US, Europe, Asia-Pacific outside China and the rest of the world (Amazon 32%, Microsoft 23%,
Google 12% outside China, 2024Q2); local champions (Fujitsu and NTT in Japan, Naver and KT in Korea,
Telstra in Australia) reach only the top six.
(<a href="https://www.srgresearch.com/articles/cloud-is-a-global-market-apart-from-china">Synergy</a>)</li>
<li><b>The developer data adds texture revenue cannot.</b> Azure's adoption gap to AWS nearly closes
in Germany and the United Kingdom (Microsoft's enterprise base), while Google Cloud over-indexes in
India, Brazil and Africa: Microsoft is strong in European enterprises, Google with developer-led,
mobile-first markets.</li>
<li><b>China's growth is now AI-driven and consolidating.</b> Spending re-accelerated to +16% a year
($11.6B, 2025Q1) on AI demand "despite US export restrictions on advanced semiconductor access": the
AI cycle is running on both sides of the wall, on different chips.
(<a href="https://www.scmp.com/tech/big-tech/article/3317760/chinas-cloud-services-spending-hits-us116-billion-first-quarter-ai-related-demand">Canalys via SCMP</a>)</li>
</ul>
</section>"""


def build() -> None:
    so = pd.read_csv(REG_DIR / "so_cloud_adoption_by_region.csv")
    so_c = pd.read_csv(REG_DIR / "so_cloud_adoption_by_country.csv")
    analyst = _analyst()
    years = sorted(so["year"].unique(), reverse=True)
    filters = theme.page_filter(None, choices=[("year", "Survey year",
                                                [(str(y), str(y)) for y in years])])
    panes = [
        kpis(so),
        theme.figure_panel(
            fig_region_adoption(so), title="Developer adoption by world region", span=7, fill=True,
            sub="Share of respondents who used each cloud; multi-select, so rows do not sum to "
                "100%. Regions are ordered by respondents.",
            foot="A developer-mindshare proxy, not revenue: enterprise spend, where Azure is "
                 f"strongest, is under-weighted by developer surveys. <a href=\"{theme.REPO}/blob/"
                 "main/pricing_tracker/prepare_so_adoption.py\">How it is derived</a>.",
            label="Developer adoption of AWS, Azure and Google Cloud by world region"),
        theme.figure_panel(
            fig_country_adoption(so_c), title="The 15 largest respondent countries", span=5,
            size="tall", sub="Azure closes the gap in Germany and the UK; Google over-indexes in "
                             "India and Brazil.",
            foot="Countries with at least 100 respondents in the year shown.",
            label="Developer adoption by country for the 15 countries with most respondents"),
        theme.figure_panel(
            fig_china(analyst), title="Mainland China, market share", span=6,
            sub="Canalys. Every leading provider is Chinese; AWS and Azure sit inside the dashed "
                "\"others\" line.",
            label="Mainland China cloud market share by provider"),
        theme.figure_panel(
            fig_europe(analyst), title="Europe, market share", span=6,
            sub="Synergy. Local providers tripled revenue yet fell from 29% to 15% of their home "
                "market as it grew about six times around them.",
            label="Share of the European cloud market held by the US big three and European providers"),
    ]
    body = (filters + '<section class="bento" aria-label="Regional market structure">'
            + "".join(panes) + "</section>" + WHY)
    html = theme.page(
        slug="regional.html",
        title="Cloud Market by Region: who wins where, and why",
        description=("Developer adoption by region and country from Stack Overflow survey "
                     "microdata, the structure of the China market, and Europe's local-provider "
                     "decline."),
        headline="The global cloud market is three different markets",
        lede=("Worldwide share looks settled until it is split by geography: China has almost "
              "none of the same names on the board, and Europe has been losing its own."),
        meta=(f"Stack Overflow survey {min(years)}–{max(years)} · Canalys · IDC · Synergy"),
        body=body,
    )
    theme.write("regional.html", html)


if __name__ == "__main__":
    build()
