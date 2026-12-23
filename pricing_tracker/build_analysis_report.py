"""Build docs/analysis.html — causal-flavored analyses on the market data.

1. Interrupted time series (event study) around the ChatGPT launch (2022-11-30):
   fit a log-linear pre-trend on segment revenue (AWS, Google Cloud), project it forward
   as the counterfactual, and compare with actuals. The page computes the default window
   (2021Q1-2022Q4) here and lets the reader refit on another in the browser (report.js
   runs the same least-squares fit). Azure is shown through Microsoft's own disclosed
   growth metric instead: the Intelligent Cloud series has a 2024Q3 definition break.
2. The capex supercycle: firm-wide quarterly capex for the three parents.
3. A designed A/B experiment (clearly labelled SIMULATED) demonstrating power analysis,
   an SRM check and a two-proportion z-test (ab_experiment.py), with a sample-size
   calculator that uses the same formula.

This is observational data: the ITS estimates describe deviation from a pre-trend, not a
clean causal effect; the confounders (the 2023 cost-optimization slowdown, interest rates)
are named on the page.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

import ab_experiment
from common import REPO_ROOT
import theme
from theme import attr, bi, tr, yi_usd

MARKET_DIR = REPO_ROOT / "data" / "market_history"
COLORS = theme.PROVIDER
TOK = theme.TOK
# The parents carry their cloud's colour: Amazon is AWS, Microsoft Azure, Alphabet Google.
PARENTS = (("Amazon", "amazon_capex_musd", "AWS"), ("Microsoft", "microsoft_capex_musd", "Azure"),
           ("Alphabet", "alphabet_capex_musd", "GCP"))
CHATGPT = pd.Timestamp("2022-11-30")
PRE_WINDOW = ("2021Q1", "2022Q4")
WINDOW_STARTS = ["2019Q1", "2020Q1", "2021Q1", "2022Q1"]
NAMES = {"AWS": "AWS", "GCP": "Google Cloud", "Azure": "Azure"}
QUARTER = tr("Quarter", "季度")


def _fin() -> pd.DataFrame:
    df = pd.read_csv(MARKET_DIR / "quarterly_financials.csv")
    df["date"] = pd.PeriodIndex(df["quarter"], freq="Q").to_timestamp()
    df["t"] = (df["date"].dt.year - 2016) * 4 + df["date"].dt.quarter - 1
    return df


def math_growth(slope: float) -> float:
    return (np.exp(slope) - 1) * 100


def its_stats(df: pd.DataFrame, provider: str, window: tuple[str, str] = PRE_WINDOW) -> dict:
    """Fit log(revenue) = a + b·t on the pre window; compare the post-event quarters with the
    projected trend. report.js repeats this fit for the window the reader picks."""
    d = df[(df["provider"] == provider) & df["revenue_musd"].notna()].sort_values("t")
    pre = d[(d["quarter"] >= window[0]) & (d["quarter"] <= window[1])]
    slope, intercept = np.polyfit(pre["t"], np.log(pre["revenue_musd"]), 1)
    d = d[d["quarter"] >= window[0]].copy()
    d["counterfactual"] = np.exp(intercept + slope * d["t"])
    post = d[d["date"] > CHATGPT]
    last = post.iloc[-1]
    return {
        "pre_growth_qoq": math_growth(slope),
        "cum_lift_busd": (post["revenue_musd"] - post["counterfactual"]).sum() / 1000,
        "last_q": last["quarter"],
        "last_gap_pct": (last["revenue_musd"] / last["counterfactual"] - 1) * 100,
    }


def its_payload(df: pd.DataFrame) -> dict:
    series = {}
    for p in ("AWS", "GCP"):
        d = df[(df["provider"] == p) & df["revenue_musd"].notna()].sort_values("t")
        series[p] = [[r.quarter, int(r.t), float(r.revenue_musd)] for r in d.itertuples()]
    return {"event": CHATGPT.strftime("%Y-%m-%d"), "end": PRE_WINDOW[1], "starts": WINDOW_STARTS,
            "start": PRE_WINDOW[0], "names": {"AWS": "AWS", "GCP": "Google Cloud"},
            "series": series}


def fig_growth_event(df: pd.DataFrame) -> tuple[go.Figure, dict]:
    """YoY revenue growth around the ChatGPT launch: deceleration into the 2023
    optimization trough, then re-acceleration as AI workloads scaled."""
    fig = go.Figure()
    stats, series = {}, {}
    for provider in ("AWS", "GCP"):
        d = df[(df["provider"] == provider) & df["revenue_musd"].notna()].copy()
        d["yoy"] = d["revenue_musd"].pct_change(4) * 100
        series[provider] = d.dropna(subset=["yoy"])[["date", "quarter", "yoy"]]
    az = pd.read_csv(MARKET_DIR / "azure_yoy_growth.csv")
    az["date"] = pd.PeriodIndex(az["quarter"], freq="Q").to_timestamp()
    az["yoy"] = az["azure_yoy_growth_pct"]
    series["Azure"] = az[["date", "quarter", "yoy"]]
    names = {"AWS": "AWS", "GCP": "Google Cloud",
             "Azure": tr("Azure, as disclosed by Microsoft", "Azure（Microsoft 揭露的數字）")}
    for provider in ("AWS", "Azure", "GCP"):
        d = series[provider]
        d = d[d["quarter"] >= "2021Q1"]
        fig.add_trace(go.Scatter(
            x=d["date"], y=d["yoy"], name=names[provider], mode="lines+markers",
            meta={"provider": provider}, line=dict(color=COLORS[provider], width=theme.LINE),
            marker=dict(color=COLORS[provider], **theme.MARKER),
            hovertemplate=NAMES[provider] + " <b>%{y:.0f}%</b><extra></extra>"))
        post = d[d["date"] > CHATGPT]
        trough = post.loc[post["yoy"].idxmin()]
        latest = post.iloc[-1]
        stats[provider] = {"trough_q": trough["quarter"], "trough": trough["yoy"],
                           "latest_q": latest["quarter"], "latest": latest["yoy"]}
    theme.add_events(fig, [(CHATGPT, "ChatGPT")])
    fig.update_layout(hovermode="x unified", meta={"xformat": "quarter", "xlabel": QUARTER},
                      yaxis=dict(title=dict(text=tr("revenue growth, year over year", "營收年增率")),
                                 ticksuffix="%"))
    fig.update_xaxes(type="date", hoverformat="%Y Q%q", showgrid=False)
    return fig, stats


def fig_capex() -> tuple[go.Figure, dict]:
    cap = pd.read_csv(MARKET_DIR / "quarterly_capex.csv")
    cap["date"] = pd.PeriodIndex(cap["quarter"], freq="Q").to_timestamp()
    fig = go.Figure()
    for company, col, provider in PARENTS:
        fig.add_trace(go.Scatter(
            x=cap["date"], y=cap[col] / 1000, name=company, stackgroup="capex", mode="lines",
            meta={"provider": provider}, fillcolor=COLORS[provider],
            line=dict(color=TOK["panel"], width=1.5),
            hovertemplate=company + " <b>$%{y:,.1f}B</b><extra></extra>"))
    theme.add_events(fig, [(CHATGPT, "ChatGPT")])
    fig.update_layout(hovermode="x unified", meta={"xformat": "quarter", "xlabel": QUARTER},
                      yaxis=dict(title=dict(text=tr("capex, $B per quarter, stacked",
                                                    "每季資本支出（十億美元，堆疊）")),
                                 tickprefix="$", ticksuffix="B", rangemode="tozero"))
    fig.update_xaxes(type="date", hoverformat="%Y Q%q", showgrid=False)
    last = cap.iloc[-1]
    year_ago = cap.iloc[-5]
    cols = [c for _, c, _ in PARENTS]
    total, before = float(last[cols].sum()), float(year_ago[cols].sum())
    return fig, {"quarter": last["quarter"], "total": total, "yoy": (total / before - 1) * 100}


def ab_section() -> str:
    r = ab_experiment.run()
    ship = r["significant"] and r["ci_pp"][0] > 0
    decision = bi('<span class="verdict verdict--good">Ship it</span>: the lift is significant and '
                  'the lower end of its confidence interval is above zero.',
                  '<span class="verdict verdict--good">上線</span>：提升幅度顯著，且信賴區間的下限'
                  '高於 0。') if ship else bi(
        '<span class="verdict verdict--critical">Do not ship yet</span>: the effect is not '
        'distinguishable from zero at α = 0.05.',
        '<span class="verdict verdict--critical">先不要上線</span>：在 α = 0.05 下，效果與 0 '
        '沒有顯著差異。')
    n_arm, days = r["n_target_per_arm"], r["days_needed"]
    srm = f"χ² = {r['srm_chi2']:.2f}"
    design = theme.static_table([(bi("Design", "設計"), False), (bi("Value", "內容"), False)], [
        [bi("Hypothesis", "假設"),
         bi("The price-comparison widget raises sign-up conversion (baseline 4.0%)",
            "比價小工具能提高註冊轉換率（基準 4.0%）")],
        [bi("Minimum detectable effect", "最小可偵測效果"),
         bi("+0.5 pp (α = 0.05 two-sided, power 0.80)", "+0.5 pp（α = 0.05 雙尾，檢定力 0.80）")],
        [bi("Required sample (power analysis)", "所需樣本數（檢定力分析）"),
         bi(f"{n_arm:,} per arm → {days} days at ~1,400 visitors a day",
            f"每組 {n_arm:,} 人 → 以每天約 1,400 位訪客計需 {days} 天")],
        [bi("Sample-ratio mismatch check", "樣本比例不符（SRM）檢查"),
         bi(f"{srm}: " + ("no mismatch" if r["srm_ok"] else "mismatch, investigate the assignment"),
            f"{srm}：" + ("比例沒有不符" if r["srm_ok"] else "比例不符，需檢查分組機制"))],
    ], caption=bi("Experiment design", "實驗設計"))

    def conv(rate, k, n):
        return bi(f"{rate:.2%} ({k:,} of {n:,})", f"{rate:.2%}（{n:,} 人中 {k:,} 人）")
    lo, hi = r["ci_pp"]
    result = theme.static_table([(bi("Result", "結果"), False), (bi("Value", "數值"), False)], [
        [bi("Control conversion", "對照組轉換率"), conv(r["cvr_control"], r["conv_control"], r["n_control"])],
        [bi("Treatment conversion", "實驗組轉換率"),
         conv(r["cvr_treatment"], r["conv_treatment"], r["n_treatment"])],
        [bi("Lift", "提升幅度"), bi(f"{r['lift_pp']:+.2f} pp (95% CI {lo:+.2f} to {hi:+.2f} pp)",
                                f"{r['lift_pp']:+.2f} pp（95% 信賴區間 {lo:+.2f} 至 {hi:+.2f} pp）")],
        [bi("Two-proportion z-test", "兩比例 z 檢定"), f"z = {r['z']:.2f}, p = {r['p_value']:.4f}"],
        [bi("Decision", "決策"), decision],
    ], caption=bi("Experiment result", "實驗結果"))
    seg = lambda sid, values, on: "".join(  # noqa: E731
        f'<button type="button" data-value="{v}" aria-pressed="{str(v == on).lower()}">{t}</button>'
        for v, t in values)
    power = f"""<div class="filters filters--plain" role="group"{attr("aria-label", "Sample size inputs", "樣本數輸入")}>
  <label class="field"><span class="field__label">{bi("Baseline, %", "基準轉換率，%")}</span><input type="number" id="pw-base" min="0.1" max="50" step="0.1" value="{ab_experiment.BASELINE_CVR * 100:g}" inputmode="decimal"></label>
  <label class="field"><span class="field__label">{bi("Lift to detect, pp", "要偵測的提升幅度，pp")}</span><input type="number" id="pw-mde" min="0.05" max="20" step="0.05" value="{ab_experiment.MDE_PP * 100:g}" inputmode="decimal"></label>
  <div class="field"><span class="field__label" id="pw-alpha-l">{bi("Significance", "顯著水準")}</span><div class="seg" id="pw-alpha" role="group" aria-labelledby="pw-alpha-l">{seg("pw-alpha", (("0.01", "0.01"), ("0.05", "0.05"), ("0.1", "0.10")), "0.05")}</div></div>
  <div class="field"><span class="field__label" id="pw-power-l">{bi("Power", "檢定力")}</span><div class="seg" id="pw-power" role="group" aria-labelledby="pw-power-l">{seg("pw-power", (("0.8", "0.80"), ("0.9", "0.90"), ("0.95", "0.95")), "0.8")}</div></div>
  <label class="field"><span class="field__label">{bi("Visitors a day", "每日訪客數")}</span><input type="number" id="pw-daily" min="1" max="10000000" step="1" value="{ab_experiment.DAILY_VISITORS}" inputmode="numeric"></label>
</div>
<section class="bento"{attr("aria-label", "Sample size calculator", "樣本數計算器")}>
  {theme.stats([], sid="pw-stats")}
  {theme.panel(bi("Sample needed against the lift to detect", "所需樣本數與要偵測的提升幅度"),
               '<div class="chart chart--sm" id="c-power" role="img"'
               + attr("aria-label", "Required sample per arm against the minimum detectable lift",
                      "每組所需樣本數與最小可偵測提升幅度的關係") + '></div>',
               sub=bi("Per arm, on a log scale; the dot is the lift entered above.",
                      "每組人數，對數刻度；圓點是上方輸入的提升幅度。"), span=12, pid="p-power")}
</section>"""
    code = f'<a href="{theme.REPO}/blob/main/pricing_tracker/ab_experiment.py">ab_experiment.py</a>'
    return f"""
<section class="doc" aria-labelledby="ab-h">
<h2 id="ab-h">{bi("A designed experiment: pricing-page A/B test", "設計一個實驗：價格頁 A/B 測試")} <span class="badge">{bi("Simulated data", "模擬資料")}</span></h2>
<p>{bi("""<b>Scenario.</b> A cloud provider tests whether a live per-GPU price-comparison widget on its
pricing page lifts trial sign-ups against the static price list. Real experiment data is
proprietary, so the outcomes here are <b>simulated</b> (numpy, fixed seed): the point is the design
discipline, not the numbers.""",
"""<b>情境。</b>一家雲端供應商想測試：在價格頁放上即時的每 GPU 比價小工具，相較於靜態價目表，
能不能提高試用註冊數。真實的實驗資料是企業機密，所以這裡的結果是<b>模擬</b>的（numpy，固定亂數種子）：
重點在設計的嚴謹度，不在數字本身。""")}</p>
{design}
{result}
<p class="small">{bi(f"""Handled in the design: novelty effects argue for running the full pre-committed
duration even after early significance; the sample-ratio check guards against broken
randomization; conversion is a binomial metric, so no variance reduction (CUPED) was needed.
Code: {code}.""",
f"""設計中已處理：因為新奇效應，即使提早出現顯著結果，也要跑完事先承諾的期間；樣本比例檢查能抓出
隨機分組出錯；轉換率是二項指標，所以不需要變異數縮減（CUPED）。程式碼：{code}。""")}</p>
<h3>{bi("Size your own test", "估算你自己的實驗")}</h3>
<p>{bi("The same two-proportion formula the design used, for any baseline and lift.",
       "使用與上面設計相同的兩比例公式，可套用任何基準轉換率與提升幅度。")}</p>
</section>
{power}"""


def build() -> None:
    df = _fin()
    fig_g, gs = fig_growth_event(df)
    s_aws, s_gcp = its_stats(df, "AWS"), its_stats(df, "GCP")
    fig_cap, cap = fig_capex()
    starts = "".join(f'<button type="button" data-value="{q}" aria-pressed='
                     f'"{str(q == PRE_WINDOW[0]).lower()}">{q}</button>' for q in WINDOW_STARTS)
    its_controls = (f'<div class="filters filters--plain" role="group"'
                    f'{attr("aria-label", "Event study settings", "事件研究設定")}>'
                    f'<div class="field"><span class="field__label" id="its-p-l">{bi("Provider", "供應商")}</span>'
                    '<div class="seg" id="its-provider" role="group" aria-labelledby="its-p-l">'
                    '<button type="button" data-value="AWS" aria-pressed="true">AWS</button>'
                    '<button type="button" data-value="GCP" aria-pressed="false">Google Cloud'
                    '</button></div></div>'
                    f'<div class="field"><span class="field__label" id="its-w-l">{bi("Pre-trend from", "事前趨勢起點")}'
                    f'</span><div class="seg" id="its-start" role="group" aria-labelledby="its-w-l">{starts}'
                    '</div></div></div>')
    trough = theme.stats([
        theme.stat(bi("Combined capex, " + cap["quarter"], "合計資本支出，" + cap["quarter"]),
                   f"${cap['total'] / 1000:,.0f}B", hero=True,
                   sub=bi(f"Amazon, Microsoft and Alphabet, {cap['yoy']:+.0f}% on a year before",
                          f"Amazon、Microsoft 與 Alphabet，年增 {cap['yoy']:+.0f}%")),
    ] + [theme.stat(bi(f"{NAMES[p]} growth, trough to latest", f"{NAMES[p]} 成長率，谷底到最新"),
                    f"{gs[p]['trough']:.0f}% → {gs[p]['latest']:.0f}%", provider=p,
                    sub=bi(f"year over year, {gs[p]['trough_q']} to {gs[p]['latest_q']}",
                           f"年增率，{gs[p]['trough_q']} 至 {gs[p]['latest_q']}"))
         for p in ("AWS", "Azure", "GCP")])
    a, g, z = gs["AWS"], gs["GCP"], gs["Azure"]
    readme = f"{theme.REPO}/blob/main/data/market_history/README.md"
    body = f"""<section class="bento"{attr("aria-label", "Headline figures", "重點數字")}>{trough}</section>
<section class="doc" aria-labelledby="g-h">
<h2 id="g-h">{bi("Growth bent twice", "成長轉彎了兩次")}</h2>
<p>{bi(f"""Growth slowed going into the AI era, as enterprises cut cloud bills through 2023, and
then bent back up as AI workloads scaled: AWS bottomed at <b>{a['trough']:.0f}%</b> a year
in {a['trough_q']} and is back to <b>{a['latest']:.0f}%</b>; Google Cloud went from
{g['trough']:.0f}% to {g['latest']:.0f}%, Azure (Microsoft's own metric) from
{z['trough']:.0f}% to {z['latest']:.0f}%. A re-acceleration this size, at all
three providers at once, in a maturing market, is the clearest fingerprint of the AI demand
shock.""",
f"""進入 AI 時代時成長先放緩，因為企業在 2023 年一整年都在砍雲端帳單；隨著 AI 工作負載擴大，
成長又往上彎：AWS 在 {a['trough_q']} 觸底，年增 <b>{a['trough']:.0f}%</b>，如今回到
<b>{a['latest']:.0f}%</b>；Google Cloud 從 {g['trough']:.0f}% 到 {g['latest']:.0f}%，
Azure（Microsoft 自己的指標）從 {z['trough']:.0f}% 到 {z['latest']:.0f}%。在逐漸成熟的市場裡，
三家同時出現這麼大幅度的重新加速，是 AI 需求衝擊最清楚的指紋。""")}</p>
</section>
<section class="bento"{attr("aria-label", "Revenue growth around the ChatGPT launch", "ChatGPT 推出前後的營收成長")}>
  {theme.figure_panel(fig_g, title=bi("Revenue growth around the ChatGPT launch", "ChatGPT 推出前後的營收成長"),
                      span=12,
                      sub=bi("Year over year. AWS and Google Cloud computed from revenue; Azure as "
                             "Microsoft discloses it.",
                             "年增率。AWS 與 Google Cloud 由營收計算；Azure 採用 Microsoft 揭露的數字。"),
                      label=("Year-over-year revenue growth of AWS, Azure and Google Cloud since 2021",
                             "2021 年以來 AWS、Azure 與 Google Cloud 的營收年增率"))}
</section>
<section class="doc" aria-labelledby="its-h">
<h2 id="its-h">{bi("The level view: actual revenue against a continued pre-trend",
                   "水準觀點：實際營收對照延續的事前趨勢")}</h2>
<p>{bi(f"""A level counterfactual gives a humbler answer. Fit the {PRE_WINDOW[0]}–{PRE_WINDOW[1]} trend
(log-linear) and project it forward: through {s_gcp['last_q']}, Google Cloud sits
<b>{s_gcp['last_gap_pct']:+.0f}%</b> and AWS <b>{s_aws['last_gap_pct']:+.0f}%</b> against that
path. Even the AI surge has not restored boom-era compounding; it reversed the 2023 slide. The
answer depends on the window the trend is fitted on, so pick one below: the fit reruns in your
browser.""",
f"""從水準的反事實來看，答案保守得多。以 {PRE_WINDOW[0]}–{PRE_WINDOW[1]} 配適趨勢（對數線性）並向後延伸：
到 {s_gcp['last_q']} 為止，Google Cloud 相對這條路徑為 <b>{s_gcp['last_gap_pct']:+.0f}%</b>，
AWS 為 <b>{s_aws['last_gap_pct']:+.0f}%</b>。即使是 AI 熱潮，也沒有恢復榮景時期的複利成長；它扭轉的是
2023 年的下滑。答案取決於用哪段期間配適趨勢，所以請在下面挑一段：配適會在你的瀏覽器裡重跑。""")}</p>
</section>
{its_controls}
<section class="bento"{attr("aria-label", "Interrupted time series", "中斷時間序列")}>
  {theme.stats([], sid="its-stats")}
  {theme.panel(bi("Actual revenue against the counterfactual", "實際營收對照反事實"),
               '<div class="chart chart--lg" id="c-its" role="img"'
               + attr("aria-label", "Actual quarterly revenue against the projected pre-trend",
                      "每季實際營收對照延伸的事前趨勢") + '></div>',
               sub='<span id="its-sub"></span>', span=12, pid="p-its",
               foot=bi("The shaded quarters are the fit window; the area between the lines after the "
                       "launch is the gap to the trend.",
                       "陰影的季度是配適期間；推出後兩條線之間的面積，就是與趨勢的差距。"))}
</section>
{theme.data_script("its-data", its_payload(df))}
<section class="doc" aria-labelledby="nc-h">
<h2 id="nc-h">{bi("Why this is not a clean causal estimate", "為什麼這不是乾淨的因果估計")}</h2>
<p>{bi("""One event and no control group: the 2023 enterprise cost-optimization wave and interest rates
are confounders, the level counterfactual assumes the pre-trend would have held, Google Cloud
includes Workspace, and Azure is left out of the level view because Microsoft re-defined its
segment mid-way through the post period (its own disclosed growth rate is used above instead).
This is an interrupted time series: a descriptive deviation from trend, the observational cousin
of an A/B test.""",
"""只有一個事件、沒有對照組：2023 年的企業成本優化潮與利率都是干擾因子；水準反事實假設事前趨勢
會一直維持；Google Cloud 包含 Workspace；Azure 不放進水準觀點，因為 Microsoft 在事後期間中途重新
定義了部門（上面改用它自己揭露的成長率）。這是中斷時間序列：描述偏離趨勢的程度，可以說是 A/B
測試的觀察性表親。""")}</p>
<h2 id="cap-h">{bi("The capex supercycle", "資本支出超級循環")}</h2>
<p>{bi(f"""Combined capital spending of the three parents reached <b>${cap['total'] / 1000:,.0f}B</b> in
{cap['quarter']}, {cap['yoy']:+.0f}% on a year before.""",
f"""三家母公司的合計資本支出在 {cap['quarter']} 達到 <b>{yi_usd(cap['total'])}</b>，
年增 {cap['yoy']:+.0f}%。""")}</p>
</section>
<section class="bento"{attr("aria-label", "Quarterly capex", "每季資本支出")}>
  {theme.figure_panel(fig_cap, title=bi("Quarterly capex, Amazon, Microsoft and Alphabet",
                                        "Amazon、Microsoft 與 Alphabet 的每季資本支出"), span=12,
                      sub=bi("Firm-wide, stacked. XBRL through 2026Q1, then the cash-flow statement "
                             "in each earnings release: the same line items.",
                             "全公司、堆疊。2026Q1 以前取自 XBRL，之後取自每次財報新聞稿中的現金流量表："
                             "同樣的會計科目。"),
                      foot=bi(f'Not cloud-only, and finance-lease additions are excluded; see the '
                              f'<a href="{readme}">data README</a>.',
                              f'不只雲端，且不含融資租賃新增；請見<a href="{readme}">資料說明（README）</a>。'),
                      label=("Stacked quarterly capital expenditure of Amazon, Microsoft and Alphabet",
                             "Amazon、Microsoft 與 Alphabet 的每季資本支出（堆疊）"))}
</section>
{ab_section()}"""

    html = theme.page(
        slug="analysis.html",
        title=("Did ChatGPT bend the cloud revenue curve? An event study",
               "ChatGPT 讓雲端營收曲線轉彎了嗎？事件研究"),
        description=("An interrupted time series on cloud revenue around the ChatGPT launch "
                     "with an adjustable pre-trend window, the capex supercycle from SEC filings, "
                     "and a designed A/B experiment on clearly labelled simulated data.",
                     "以中斷時間序列檢視 ChatGPT 推出前後的雲端營收，事前趨勢期間可調整；另有取自"
                     " SEC 申報文件的資本支出超級循環，以及一個使用明確標示為模擬資料的 A/B 實驗設計。"),
        headline=bi("Did ChatGPT bend the revenue curve?", "ChatGPT 讓營收曲線轉彎了嗎？"),
        lede=bi("The narrative says AI re-accelerated the cloud. An interrupted time series checks "
                "the claim instead of repeating it, and the answer moves with the counterfactual.",
                "主流說法是 AI 讓雲端重新加速。中斷時間序列是去檢驗這個說法，而不是照著複述；"
                "答案會隨反事實而改變。"),
        meta=bi("Interrupted time series on SEC filing data · simulated A/B experiment",
                "以 SEC 申報資料做的中斷時間序列 · 模擬 A/B 實驗"),
        body=body, scripts=("report.js",),
    )
    theme.write("analysis.html", html)
    print(f"AWS: gap {s_aws['last_gap_pct']:+.1f}% / cum ${s_aws['cum_lift_busd']:+,.1f}B | "
          f"GCP: gap {s_gcp['last_gap_pct']:+.1f}% / cum ${s_gcp['cum_lift_busd']:+,.1f}B")


if __name__ == "__main__":
    build()
