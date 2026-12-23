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
from theme import attr, bi, tr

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
NAMED = "%{fullData.name} "   # the trace name, translated with the figure
OTHERS = tr("Others (incl. AWS & Azure)", "其他（含 AWS 與 Azure）")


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
    value, cat_axis = ("x", "y") if horizontal else ("y", "x")
    for p in ("AWS", "Azure", "GCP"):
        vals, cats = d[PCT[p]], d[cat]
        fig.add_trace(go.Bar(
            x=vals if horizontal else cats, y=cats if horizontal else vals,
            orientation="h" if horizontal else "v", name=NAMES[p],
            meta={"provider": p, "year": str(year)}, legendgroup=p,
            marker=dict(color=COLORS[p], cornerradius=4),
            customdata=d[["respondents"]],
            hovertemplate=tr(
                NAMES[p] + " <b>%{" + value + ":.1f}%</b> of %{customdata[0]:,} respondents"
                "<extra>%{" + cat_axis + "}</extra>",
                NAMES[p] + " <b>%{" + value + ":.1f}%</b>，共 %{customdata[0]:,} 位受訪者"
                "<extra>%{" + cat_axis + "}</extra>")))


USED = tr("developers who used it", "使用過的開發者比例")


def fig_region_adoption(so: pd.DataFrame):
    latest = so[so["year"] == so["year"].max()]
    order = latest.sort_values("respondents", ascending=False)["region"].tolist()
    fig = go.Figure()
    for year, d in so.groupby("year"):
        _bars(fig, d.set_index("region").reindex(order).reset_index(), "region", int(year))
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08, hovermode="closest",
                      meta={"xlabel": tr("Region", "區域")},
                      yaxis=dict(title=dict(text=USED), ticksuffix="%",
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
                      meta={"xlabel": tr("Country", "國家")},
                      xaxis=dict(title=dict(text=USED), ticksuffix="%",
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
            hovertemplate=NAMED + "<b>%{y:.0f}%</b><extra></extra>"))
    fig.update_layout(hovermode="x unified",
                      meta={"xformat": "quarter", "xlabel": tr("Quarter", "季度")},
                      yaxis=dict(title=dict(text=tr("share of mainland China", "中國大陸市占率")),
                                 ticksuffix="%",
                                 rangemode="tozero"))
    fig.update_xaxes(type="date", hoverformat="%Y Q%q", showgrid=False)
    return fig


def fig_europe(analyst: pd.DataFrame):
    d = analyst[analyst["region"] == "Europe"].sort_values("date")
    fig = go.Figure()
    styles = {"Amazon+Microsoft+Google combined":
              (TOK["ink2"], "solid", tr("Amazon, Microsoft and Google", "Amazon、Microsoft 與 Google")),
              "European providers combined":
              (TOK["s4"], "dash", tr("European providers", "歐洲本土業者"))}
    for provider, (color, dash, name) in styles.items():
        seg = d[d["provider"] == provider]
        fig.add_trace(go.Scatter(
            x=seg["date"], y=seg["share_pct"], name=name, mode="lines+markers", connectgaps=True,
            line=dict(color=color, dash=dash, width=theme.LINE),
            marker=dict(color=color, **theme.MARKER),
            hovertemplate=NAMED + "<b>%{y:.0f}%</b><extra></extra>"))
    fig.update_layout(hovermode="x unified", meta={"xlabel": tr("Period", "期間")},
                      yaxis=dict(title=dict(text=tr("share of the European market", "歐洲市場市占率")),
                                 ticksuffix="%",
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
        tiles = [theme.stat(bi(f"Developers surveyed, {year}", f"受訪開發者，{year}"), f"{n:,}",
                            hero=True, sub=bi(f"Stack Overflow survey, {len(d)} world regions",
                                              f"Stack Overflow 調查，{len(d)} 個世界區域"))]
        for p in ("AWS", "Azure", "GCP"):
            share = float((d[PCT[p]] * d["respondents"]).sum() / n)
            tiles.append(theme.stat(bi(f"{NAMES[p]}, {year}", f"{NAMES[p]},{year}"), f"{share:.0f}%",
                                    provider=p,
                                    sub=bi("of respondents used it, weighted across regions",
                                           "的受訪者使用過，跨區域加權")))
        rows.append(theme.stats(tiles, when=f"year={year}", hidden=int(year) != latest))
    return "".join(rows)


SYNERGY_CHINA = "https://www.srgresearch.com/articles/cloud-is-a-global-market-apart-from-china"
def _via(url: str, firm: str, outlet: str) -> str:
    """A link to an analyst figure as a news outlet reported it."""
    return f'<a href="{url}">{bi(f"{firm} via {outlet}", f"{firm}（{outlet} 報導）")}</a>'


SEP = bi(", ", "、")   # a list of sources inside Chinese text takes the enumeration comma
SOURCES = {
    "china": (f'<a href="{SYNERGY_CHINA}">Synergy</a>' + SEP
              + _via("https://www.theregister.com/2021/12/09/china_cloud_market/", "Canalys", "The Register")
              + SEP + _via("https://kr-asia.com/alibaba-cloud-is-accelerating-its-reform-to-achieve-"
                           "profitability-this-year", "IDC", "KrASIA")),
    "europe": ('<a href="https://www.srgresearch.com/articles/european-cloud-providers-local-market-'
               'share-now-holds-steady-at-15">Synergy 2025</a>'),
    "uniform": f'<a href="{SYNERGY_CHINA}">Synergy</a>',
    "ai": _via("https://www.scmp.com/tech/big-tech/article/3317760/chinas-cloud-services-spending-"
               "hits-us116-billion-first-quarter-ai-related-demand", "Canalys", "SCMP"),
}
WHY_ITEMS = [
    ("""<b>China is structurally closed, not just competitive.</b> Synergy (2024): "western cloud
providers are severely restricted from competing in the Chinese market": all top-ten providers in
China are Chinese, and foreign clouds operate through local partnerships, which left AWS and Azure
inside a roughly 20% "others" bucket (Canalys 2021) and AWS fifth in IaaS with 8.1% (IDC 2023).""",
     """<b>中國是結構性封閉，不只是競爭激烈。</b>Synergy（2024）：「西方雲端業者在中國市場的競爭
受到嚴格限制」：中國前十大業者全是中國公司，外國雲端只能透過本地合作夥伴營運，因此 AWS 與 Azure
落在大約 20% 的「其他」類別裡（Canalys 2021），AWS 在 IaaS 排第五、市占 8.1%（IDC 2023）。""",
     "china"),
    ("""<b>Europe lost share through scale, not regulation.</b> European providers tripled revenue from
2017 to 2024, but their home-market share fell from 29% to 15% because the market grew about six
times and the US big three now invest "~€10 billion every quarter" in European capex: "a game of
scale… no European companies have come close" (Synergy's John Dinsdale). Survivors (SAP and
Deutsche Telekom at 2% each, OVHcloud, Orange) settled into sovereignty and niche roles.""",
     """<b>歐洲失去市占是因為規模，不是法規。</b>歐洲業者的營收在 2017 到 2024 年間成長為三倍，
本土市占率卻從 29% 掉到 15%，因為市場擴大了約六倍，而美國三大業者現在每季在歐洲投入「約 100 億歐元」
的資本支出：「這是規模的遊戲……沒有任何歐洲公司接近」（Synergy 的 John Dinsdale）。存活下來的業者
（SAP 與 Deutsche Telekom 各 2%、OVHcloud、Orange）轉向主權雲與利基市場。""",
     "europe"),
    ("""<b>Outside China, the market is strikingly uniform.</b> The big three hold the same ranking in
the US, Europe, Asia-Pacific outside China and the rest of the world (Amazon 32%, Microsoft 23%,
Google 12% outside China, 2024Q2); local champions (Fujitsu and NTT in Japan, Naver and KT in Korea,
Telstra in Australia) reach only the top six.""",
     """<b>中國以外，市場出奇一致。</b>三大業者在美國、歐洲、中國以外的亞太地區與世界其他地區排名
都一樣（中國以外：Amazon 32%、Microsoft 23%、Google 12%，2024Q2）；在地龍頭（日本的 Fujitsu 與 NTT、
韓國的 Naver 與 KT、澳洲的 Telstra）最多只擠進前六。""",
     "uniform"),
    ("""<b>The developer data adds texture revenue cannot.</b> Azure's adoption gap to AWS nearly closes
in Germany and the United Kingdom (Microsoft's enterprise base), while Google Cloud over-indexes in
India, Brazil and Africa: Microsoft is strong in European enterprises, Google with developer-led,
mobile-first markets.""",
     """<b>開發者資料補上營收看不到的細節。</b>在德國與英國（Microsoft 的企業客戶基礎），Azure 與
AWS 的使用率差距幾乎消失；Google Cloud 則在印度、巴西與非洲高於平均：Microsoft 強在歐洲企業，
Google 強在由開發者主導、行動優先的市場。""",
     None),
    ("""<b>China's growth is now AI-driven and consolidating.</b> Spending re-accelerated to +16% a year
($11.6B, 2025Q1) on AI demand "despite US export restrictions on advanced semiconductor access": the
AI cycle is running on both sides of the wall, on different chips.""",
     """<b>中國的成長現在由 AI 驅動，而且正在整併。</b>在 AI 需求帶動下，支出重新加速到年增 16%
（2025Q1 為 116 億美元），「儘管美國限制先進半導體的取得」：AI 循環在牆的兩邊同時運轉，只是用的晶片不同。""",
     "ai"),
]


def why() -> str:
    items = "".join(
        f"<li>{bi(en, zh)}" + (bi(" (", "（") + SOURCES[src] + bi(")", "）") if src else "") + "</li>\n"
        for en, zh, src in WHY_ITEMS)
    return f"""
<section class="doc" aria-labelledby="why-h">
<h2 id="why-h">{bi("Why the map looks like this", "為什麼地圖長這樣")}</h2>
<ul>
{items}</ul>
</section>"""


def build() -> None:
    so = pd.read_csv(REG_DIR / "so_cloud_adoption_by_region.csv")
    so_c = pd.read_csv(REG_DIR / "so_cloud_adoption_by_country.csv")
    analyst = _analyst()
    years = sorted(so["year"].unique(), reverse=True)
    filters = theme.page_filter(None, choices=[("year", bi("Survey year", "調查年份"),
                                                [(str(y), str(y)) for y in years])])
    derived = f"{theme.REPO}/blob/main/pricing_tracker/prepare_so_adoption.py"
    panes = [
        kpis(so),
        theme.figure_panel(
            fig_region_adoption(so), title=bi("Developer adoption by world region", "各世界區域的開發者使用率"),
            span=7, fill=True,
            sub=bi("Share of respondents who used each cloud; multi-select, so rows do not sum to "
                   "100%. Regions are ordered by respondents.",
                   "使用過各雲端的受訪者比例；可複選，所以加總不是 100%。區域依受訪人數排序。"),
            foot=bi("A developer-mindshare proxy, not revenue: enterprise spend, where Azure is "
                    f'strongest, is under-weighted by developer surveys. <a href="{derived}">How it '
                    "is derived</a>.",
                    "這是開發者心占率的代理指標，不是營收：Azure 最強的企業支出，在開發者調查裡的權重"
                    f'偏低。<a href="{derived}">推導方式</a>。'),
            label=("Developer adoption of AWS, Azure and Google Cloud by world region",
                   "各世界區域開發者對 AWS、Azure 與 Google Cloud 的使用率")),
        theme.figure_panel(
            fig_country_adoption(so_c), title=bi("The 15 largest respondent countries", "受訪人數最多的 15 個國家"),
            span=5, size="tall",
            sub=bi("Azure closes the gap in Germany and the UK; Google over-indexes in India and Brazil.",
                   "Azure 在德國與英國追上差距；Google 在印度與巴西高於平均。"),
            foot=bi("Countries with at least 100 respondents in the year shown.",
                    "所選年份受訪人數至少 100 人的國家。"),
            label=("Developer adoption by country for the 15 countries with most respondents",
                   "受訪人數最多的 15 個國家的開發者使用率")),
        theme.figure_panel(
            fig_china(analyst), title=bi("Mainland China, market share", "中國大陸市占率"), span=6,
            sub=bi('Canalys. Every leading provider is Chinese; AWS and Azure sit inside the dashed '
                   '"others" line.',
                   "Canalys。領先業者全是中國公司；AWS 與 Azure 歸在虛線的「其他」裡。"),
            label=("Mainland China cloud market share by provider", "中國大陸各雲端業者的市占率")),
        theme.figure_panel(
            fig_europe(analyst), title=bi("Europe, market share", "歐洲市占率"), span=6,
            sub=bi("Synergy. Local providers tripled revenue yet fell from 29% to 15% of their home "
                   "market as it grew about six times around them.",
                   "Synergy。本土業者的營收成長為三倍，但市場擴大了約六倍，它們在本土市場的市占率"
                   "反而從 29% 掉到 15%。"),
            label=("Share of the European cloud market held by the US big three and European providers",
                   "美國三大業者與歐洲本土業者在歐洲雲端市場的市占率")),
    ]
    body = (filters
            + f'<section class="bento"{attr("aria-label", "Regional market structure", "區域市場結構")}>'
            + "".join(panes) + "</section>" + why())
    span = f"{min(years)}–{max(years)}"
    html = theme.page(
        slug="regional.html",
        title=("Cloud Market by Region: who wins where, and why",
               "各區域雲端市場：誰在哪裡勝出、為什麼"),
        description=("Developer adoption by region and country from Stack Overflow survey "
                     "microdata, the structure of the China market, and Europe's local-provider "
                     "decline.",
                     "以 Stack Overflow 調查原始資料呈現各區域與國家的開發者使用率、中國市場的結構，"
                     "以及歐洲本土業者的衰退。"),
        headline=bi("The global cloud market is three different markets",
                    "全球雲端市場其實是三個不同的市場"),
        lede=bi("Worldwide share looks settled until it is split by geography: China has almost "
                "none of the same names on the board, and Europe has been losing its own.",
                "全球市占率看似底定，按地理切開就不一樣了：中國的排行榜上幾乎沒有同樣的名字，"
                "歐洲則一直在流失自家業者。"),
        meta=bi(f"Stack Overflow survey {span} · Canalys · IDC · Synergy",
                f"Stack Overflow 調查 {span} · Canalys · IDC · Synergy"),
        body=body,
    )
    theme.write("regional.html", html)


if __name__ == "__main__":
    build()
