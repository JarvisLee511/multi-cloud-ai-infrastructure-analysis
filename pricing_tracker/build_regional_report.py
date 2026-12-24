"""Build docs/regional.html — who wins where, and why.

Three independent regional lenses, each with its own data source:
1. Developer adoption by world region and country (Stack Overflow survey microdata,
   derived by prepare_so_adoption.py), a demand-side proxy, one survey year at a time.
2. Analyst regional share series (Canalys China, Synergy Europe) compiled from public
   press releases — data/regional/analyst_regional_share.csv.
3. The narrative: why China is a market of its own, what is left to Europe's own providers,
   and what the survey adds — each claim tied to its source, or computed from the data here.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from common import REPO_ROOT
from i18n import geo_zh
from prepare_so_adoption import MIN_RESPONDENTS, REGION_MAP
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
THE = {"Netherlands", "United States", "United Kingdom", "Czech Republic", "Philippines",
       "United Arab Emirates"}   # names that take "the" inside an English sentence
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
            tiles.append(theme.stat(bi(f"{NAMES[p]}, {year}", f"{NAMES[p]}，{year}"), f"{share:.0f}%",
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
    "ai": _via("https://www.communicationstoday.co.in/?p=361617", "Canalys", "Communications Today"),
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
    ("""<b>Europe's own providers lost share to scale, then held what was left.</b> They more than
tripled their revenue from 2017 to 2024, but the market around them grew sixfold: their share fell
from 29% in 2017 to 15% in 2022 and has stayed near 15% since. US cloud providers now invest some
€10 billion a quarter in Europe, and "the cloud market is a game of scale", in the words of Synergy's
John Dinsdale. The largest of the local providers, SAP and Deutsche Telekom, hold 2% each.""",
     """<b>歐洲本土業者的市占率輸在規模，之後守住了剩下的部分。</b>2017 到 2024 年，它們的營收成長為
三倍以上，但整個市場擴大為六倍：市占率從 2017 年的 29% 掉到 2022 年的 15%，之後一直在 15% 上下。
美國雲端業者現在每季在歐洲投入約 100 億歐元，Synergy 的 John Dinsdale 說「雲端市場是規模的遊戲」。
本土業者裡最大的 SAP 與 Deutsche Telekom 各占 2%。""",
     "europe"),
    ("""<b>Outside China, the top three are the same everywhere.</b> Amazon, Microsoft and Google rank
in that order in the US, in Europe, in the rest of Asia-Pacific and in the rest of the world.
Worldwide they held 32%, 23% and 12% in 2024Q2, and no other company more than 4%. The places below
them vary a little by region, with Oracle, Salesforce, IBM and NTT usually competing for them.""",
     """<b>中國以外，前三名到處都一樣。</b>在美國、歐洲、中國以外的亞太地區與世界其他地區，名次都是
Amazon、Microsoft、Google。2024Q2 三家的全球市占率是 32%、23% 與 12%，其他業者都不超過 4%。再往下的
名次各區域略有不同，通常是 Oracle、Salesforce、IBM 與 NTT 在競爭。""",
     "uniform"),
    ("""<b>China's growth is now driven by AI.</b> Spending rose 16% from a year earlier to $11.6 billion
in 2025Q1: "AI is accelerating cloud adoption across the board", as Canalys put it.""",
     """<b>中國的成長現在由 AI 帶動。</b>2025Q1 的支出年增 16%，達 116 億美元；Canalys 的說法是 AI 正在
全面加速雲端的採用。""",
     "ai"),
]


def azure_ahead(so_c: pd.DataFrame) -> tuple[list[str], list[str]]:
    """The countries of one survey year where more developers used Azure than AWS, largest gap
    first: those where the gap is more than two standard errors, and the rest. One respondent
    can tick both clouds; how many did is not in this extract, so the error used is the largest
    it could be, and a gap called clear is clear whatever the overlap."""
    a, z = so_c["aws_pct"] / 100, so_c["azure_pct"] / 100
    gap = z - a
    error = ((a + z - gap ** 2) / so_c["respondents"]) ** 0.5
    d = so_c.assign(gap=gap, clear=gap > 2 * error)[gap > 0].sort_values("gap", ascending=False)
    return d.loc[d["clear"], "country"].tolist(), d.loc[~d["clear"], "country"].tolist()


def _in_text(names: list[str]) -> tuple[str, str]:
    """Country names as they read inside a sentence, in both languages."""
    short = [COUNTRY.get(n, n) for n in names]
    en = [f"the {n}" if n in THE else n for n in short]
    return (en[0] if len(en) == 1 else ", ".join(en[:-1]) + " and " + en[-1],
            "、".join(geo_zh(n) for n in short))


def developers(so: pd.DataFrame, so_c: pd.DataFrame) -> tuple[str, str]:
    """What the latest survey says that revenue does not, computed from the two extracts."""
    year = int(so_c["year"].max())
    so, so_c = so[so["year"] == year], so_c[so_c["year"] == year]
    clear, close = azure_ahead(so_c)
    pct = so_c.set_index("country")
    ahead = len(clear) + len(close)
    in_europe = all(REGION_MAP.get(c) == "Europe" for c in clear + close)
    pairs = [(c, f"{pct.at[c, 'azure_pct']:.0f}%", f"{pct.at[c, 'aws_pct']:.0f}%") for c in clear]
    clear_en = " and ".join(f"{_in_text([c])[0]} ({z} against {a})" for c, z, a in pairs)
    clear_zh = "、".join(f"{_in_text([c])[1]}（{z} 對 {a}）" for c, z, a in pairs)
    close_en, close_zh = _in_text(close)
    google = float((so["gcp_pct"] * so["respondents"]).sum() / so["respondents"].sum())
    africa = float(so.loc[so["region"] == "Africa", "gcp_pct"].iloc[0])
    india, brazil = pct.at["India", "gcp_pct"], pct.at["Brazil", "gcp_pct"]
    return (f"""<b>Developers show a split that revenue hides.</b> In the {year} survey more developers had
used AWS than Azure in {len(so_c) - ahead} of the {len(so_c)} countries with at least {MIN_RESPONDENTS}
respondents. Azure is ahead in the other {ahead}{", all in Europe" if in_europe else ""}: clearly in
{clear_en}, narrowly in {close_en}. Google Cloud reaches
{africa:.0f}% of respondents in Africa, {india:.0f}% in India and {brazil:.0f}% in Brazil, against
{google:.0f}% overall. The survey does not ask why.""",
            f"""<b>開發者調查看得到營收看不到的差異。</b>{year} 年的調查裡，受訪人數至少 {MIN_RESPONDENTS} 人的
{len(so_c)} 個國家中，有 {len(so_c) - ahead} 國用過 AWS 的開發者比 Azure 多。其餘 {ahead} 國由 Azure
領先{"，而且全在歐洲" if in_europe else ""}：{clear_zh}的差距很明確，{close_zh}則是小幅領先。
Google Cloud 在非洲有 {africa:.0f}% 的受訪者用過，印度 {india:.0f}%，巴西 {brazil:.0f}%，整體是
{google:.0f}%。這份調查沒有問原因。""")


def why(so: pd.DataFrame, so_c: pd.DataFrame) -> str:
    entries = WHY_ITEMS[:-1] + [(*developers(so, so_c), None)] + WHY_ITEMS[-1:]
    items = "".join(
        f"<li>{bi(en, zh)}" + (bi(" (", "（") + SOURCES[src] + bi(")", "）") if src else "") + "</li>\n"
        for en, zh, src in entries)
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
    top = so_c[so_c["year"] == years[0]].nlargest(15, "respondents")
    ahead_en, ahead_zh = _in_text(top.loc[top["azure_pct"] > top["aws_pct"], "country"].tolist())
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
            sub=bi(f"In {years[0]} AWS leads in all of them except {ahead_en}, where slightly more "
                   "developers had used Azure.",
                   f"{years[0]} 年除了{ahead_zh}是 Azure 略多，其餘國家都是 AWS 領先。"),
            foot=bi("Countries with at least 100 respondents in the year shown.",
                    "所選年份受訪人數至少 100 人的國家。"),
            label=("Developer adoption by country for the 15 countries with most respondents",
                   "受訪人數最多的 15 個國家的開發者使用率")),
        theme.figure_panel(
            fig_china(analyst), title=bi("Mainland China, market share", "中國大陸市占率"), span=6,
            sub=bi('Canalys. Every leading provider is Chinese; AWS and Azure are inside "others", '
                   "a single point in 2021 Q3.",
                   "Canalys。領先業者全是中國公司；AWS 與 Azure 歸在「其他」裡，只有 2021 Q3 一個點。"),
            foot=bi("Each point is the share Canalys published for that quarter. It revised its "
                    "history in 2025, so the last point is not strictly comparable with the ones "
                    "before it.",
                    "每個點都是 Canalys 為該季公布的市占率。Canalys 在 2025 年修訂過歷史數字，所以"
                    "最後一點和前面幾點不能嚴格相比。"),
            label=("Mainland China cloud market share by provider", "中國大陸各雲端業者的市占率")),
        theme.figure_panel(
            fig_europe(analyst), title=bi("Europe, market share", "歐洲市占率"), span=6,
            sub=bi("Synergy. Local providers fell from 29% of their home market in 2017 to 15% in "
                   "2022, and have held about 15% since.",
                   "Synergy。本土業者在自家市場的市占率從 2017 年的 29% 掉到 2022 年的 15%，之後一直"
                   "維持在 15% 上下。"),
            foot=bi("Each point is the share Synergy published for that period. Its 2022 article said "
                    "13% for 2022 Q2; its 2025 article puts 2022 at 15%.",
                    "每個點都是 Synergy 為該期公布的市占率。2022 年的文章寫 2022 Q2 是 13%；2025 年的"
                    "文章把 2022 年列為 15%。"),
            label=("Share of the European cloud market held by the US big three and European providers",
                   "美國三大業者與歐洲本土業者在歐洲雲端市場的市占率")),
    ]
    body = (filters
            + f'<section class="bento"{attr("aria-label", "Regional market structure", "區域市場結構")}>'
            + "".join(panes) + "</section>" + why(so, so_c))
    span = f"{min(years)}–{max(years)}"
    html = theme.page(
        slug="regional.html",
        title=("Cloud Market by Region: who wins where, and why",
               "各區域雲端市場：誰在哪裡勝出、為什麼"),
        description=("Developer adoption by region and country from Stack Overflow survey "
                     "microdata, the structure of the China market, and the share Europe's own "
                     "providers still hold.",
                     "以 Stack Overflow 調查原始資料呈現各區域與國家的開發者使用率、中國市場的結構，"
                     "以及歐洲本土業者還保有的市占率。"),
        headline=bi("The same three clouds lead everywhere except China",
                    "除了中國，到處都是同樣三家雲端領先"),
        lede=bi("China's top ten providers are all Chinese companies. In the US, Europe and the rest "
                "of Asia-Pacific the order is Amazon, Microsoft, Google, and Europe's own providers "
                "hold about 15% of their home market.",
                "中國前十大業者全是中國公司。在美國、歐洲與中國以外的亞太地區，名次都是 Amazon、"
                "Microsoft、Google；歐洲本土業者在自家市場大約只占 15%。"),
        meta=bi(f"Stack Overflow survey {span} · Canalys · IDC · Synergy",
                f"Stack Overflow 調查 {span} · Canalys · IDC · Synergy"),
        body=body,
    )
    theme.write("regional.html", html)


if __name__ == "__main__":
    build()
