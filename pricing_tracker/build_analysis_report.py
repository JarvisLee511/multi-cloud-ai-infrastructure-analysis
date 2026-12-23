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
    names = {"AWS": "AWS", "GCP": "Google Cloud", "Azure": "Azure, as disclosed by Microsoft"}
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
    fig.update_layout(hovermode="x unified", meta={"xformat": "quarter", "xlabel": "Quarter"},
                      yaxis=dict(title=dict(text="revenue growth, year over year"), ticksuffix="%"))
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
    fig.update_layout(hovermode="x unified", meta={"xformat": "quarter", "xlabel": "Quarter"},
                      yaxis=dict(title=dict(text="capex, $B per quarter, stacked"),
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
    decision = ('<span class="verdict verdict--good">Ship it</span>: the lift is significant and '
                'the lower end of its confidence interval is above zero.' if ship else
                '<span class="verdict verdict--critical">Do not ship yet</span>: the effect is '
                'not distinguishable from zero at α = 0.05.')
    design = theme.static_table([("Design", False), ("Value", False)], [
        ["Hypothesis", "The price-comparison widget raises sign-up conversion (baseline 4.0%)"],
        ["Minimum detectable effect", "+0.5 pp (α = 0.05 two-sided, power 0.80)"],
        ["Required sample (power analysis)",
         f"{r['n_target_per_arm']:,} per arm → {r['days_needed']} days at ~1,400 visitors a day"],
        ["Sample-ratio mismatch check",
         f"χ² = {r['srm_chi2']:.2f}: " + ("no mismatch" if r["srm_ok"] else
                                          "mismatch, investigate the assignment")],
    ], caption="Experiment design")
    result = theme.static_table([("Result", False), ("Value", False)], [
        ["Control conversion", f"{r['cvr_control']:.2%} ({r['conv_control']:,} of {r['n_control']:,})"],
        ["Treatment conversion",
         f"{r['cvr_treatment']:.2%} ({r['conv_treatment']:,} of {r['n_treatment']:,})"],
        ["Lift", f"{r['lift_pp']:+.2f} pp (95% CI {r['ci_pp'][0]:+.2f} to {r['ci_pp'][1]:+.2f} pp)"],
        ["Two-proportion z-test", f"z = {r['z']:.2f}, p = {r['p_value']:.4f}"],
        ["Decision", decision],
    ], caption="Experiment result")
    power = f"""<div class="filters filters--plain" role="group" aria-label="Sample size inputs">
  <label class="field"><span class="field__label">Baseline, %</span><input type="number" id="pw-base" min="0.1" max="50" step="0.1" value="{ab_experiment.BASELINE_CVR * 100:g}" inputmode="decimal"></label>
  <label class="field"><span class="field__label">Lift to detect, pp</span><input type="number" id="pw-mde" min="0.05" max="20" step="0.05" value="{ab_experiment.MDE_PP * 100:g}" inputmode="decimal"></label>
  <div class="field"><span class="field__label" id="pw-alpha-l">Significance</span><div class="seg" id="pw-alpha" role="group" aria-labelledby="pw-alpha-l"><button type="button" data-value="0.01" aria-pressed="false">0.01</button><button type="button" data-value="0.05" aria-pressed="true">0.05</button><button type="button" data-value="0.1" aria-pressed="false">0.10</button></div></div>
  <div class="field"><span class="field__label" id="pw-power-l">Power</span><div class="seg" id="pw-power" role="group" aria-labelledby="pw-power-l"><button type="button" data-value="0.8" aria-pressed="true">0.80</button><button type="button" data-value="0.9" aria-pressed="false">0.90</button><button type="button" data-value="0.95" aria-pressed="false">0.95</button></div></div>
  <label class="field"><span class="field__label">Visitors a day</span><input type="number" id="pw-daily" min="1" max="10000000" step="1" value="{ab_experiment.DAILY_VISITORS}" inputmode="numeric"></label>
</div>
<section class="bento" aria-label="Sample size calculator">
  {theme.stats([], sid="pw-stats")}
  {theme.panel("Sample needed against the lift to detect", '<div class="chart chart--sm" id="c-power" role="img" aria-label="Required sample per arm against the minimum detectable lift"></div>', sub="Per arm, on a log scale; the dot is the lift entered above.", span=12, pid="p-power")}
</section>"""
    return f"""
<section class="doc" aria-labelledby="ab-h">
<h2 id="ab-h">A designed experiment: pricing-page A/B test <span class="badge">Simulated data</span></h2>
<p><b>Scenario.</b> A cloud provider tests whether a live per-GPU price-comparison widget on its
pricing page lifts trial sign-ups against the static price list. Real experiment data is
proprietary, so the outcomes here are <b>simulated</b> (numpy, fixed seed): the point is the design
discipline, not the numbers.</p>
{design}
{result}
<p class="small">Handled in the design: novelty effects argue for running the full pre-committed
duration even after early significance; the sample-ratio check guards against broken
randomization; conversion is a binomial metric, so no variance reduction (CUPED) was needed.
Code: <a href="{theme.REPO}/blob/main/pricing_tracker/ab_experiment.py">ab_experiment.py</a>.</p>
<h3>Size your own test</h3>
<p>The same two-proportion formula the design used, for any baseline and lift.</p>
</section>
{power}"""


def build() -> None:
    df = _fin()
    fig_g, gs = fig_growth_event(df)
    s_aws, s_gcp = its_stats(df, "AWS"), its_stats(df, "GCP")
    fig_cap, cap = fig_capex()
    its_controls = ('<div class="filters filters--plain" role="group" aria-label="Event study '
                    'settings">'
                    '<div class="field"><span class="field__label" id="its-p-l">Provider</span>'
                    '<div class="seg" id="its-provider" role="group" aria-labelledby="its-p-l">'
                    '<button type="button" data-value="AWS" aria-pressed="true">AWS</button>'
                    '<button type="button" data-value="GCP" aria-pressed="false">Google Cloud'
                    '</button></div></div>'
                    '<div class="field"><span class="field__label" id="its-w-l">Pre-trend from'
                    '</span><div class="seg" id="its-start" role="group" aria-labelledby="its-w-l">'
                    + "".join(f'<button type="button" data-value="{q}" aria-pressed='
                              f'"{str(q == PRE_WINDOW[0]).lower()}">{q}</button>'
                              for q in WINDOW_STARTS)
                    + '</div></div></div>')
    trough = theme.stats([
        theme.stat("Combined capex, " + cap["quarter"], f"${cap['total'] / 1000:,.0f}B", hero=True,
                   sub=f"Amazon, Microsoft and Alphabet, {cap['yoy']:+.0f}% on a year before"),
    ] + [theme.stat(f"{NAMES[p]} growth, trough to latest", f"{gs[p]['trough']:.0f}% → "
                    f"{gs[p]['latest']:.0f}%", provider=p,
                    sub=f"year over year, {gs[p]['trough_q']} to {gs[p]['latest_q']}")
         for p in ("AWS", "Azure", "GCP")])
    body = f"""<section class="bento" aria-label="Headline figures">{trough}</section>
<section class="doc" aria-labelledby="g-h">
<h2 id="g-h">Growth bent twice</h2>
<p>Growth slowed going into the AI era, as enterprises cut cloud bills through 2023, and
then bent back up as AI workloads scaled: AWS bottomed at <b>{gs['AWS']['trough']:.0f}%</b> a year
in {gs['AWS']['trough_q']} and is back to <b>{gs['AWS']['latest']:.0f}%</b>; Google Cloud went from
{gs['GCP']['trough']:.0f}% to {gs['GCP']['latest']:.0f}%, Azure (Microsoft's own metric) from
{gs['Azure']['trough']:.0f}% to {gs['Azure']['latest']:.0f}%. A re-acceleration this size, at all
three providers at once, in a maturing market, is the clearest fingerprint of the AI demand
shock.</p>
</section>
<section class="bento" aria-label="Revenue growth around the ChatGPT launch">
  {theme.figure_panel(fig_g, title="Revenue growth around the ChatGPT launch", span=12,
                      sub="Year over year. AWS and Google Cloud computed from revenue; Azure as Microsoft discloses it.",
                      label="Year-over-year revenue growth of AWS, Azure and Google Cloud since 2021")}
</section>
<section class="doc" aria-labelledby="its-h">
<h2 id="its-h">The level view: actual revenue against a continued pre-trend</h2>
<p>A level counterfactual gives a humbler answer. Fit the {PRE_WINDOW[0]}–{PRE_WINDOW[1]} trend
(log-linear) and project it forward: through {s_gcp['last_q']}, Google Cloud sits
<b>{s_gcp['last_gap_pct']:+.0f}%</b> and AWS <b>{s_aws['last_gap_pct']:+.0f}%</b> against that
path. Even the AI surge has not restored boom-era compounding; it reversed the 2023 slide. The
answer depends on the window the trend is fitted on, so pick one below: the fit reruns in your
browser.</p>
</section>
{its_controls}
<section class="bento" aria-label="Interrupted time series">
  {theme.stats([], sid="its-stats")}
  {theme.panel("Actual revenue against the counterfactual", '<div class="chart chart--lg" id="c-its" role="img" aria-label="Actual quarterly revenue against the projected pre-trend"></div>', sub='<span id="its-sub"></span>', span=12, pid="p-its", foot="The shaded quarters are the fit window; the area between the lines after the launch is the gap to the trend.")}
</section>
{theme.data_script("its-data", its_payload(df))}
<section class="doc" aria-labelledby="nc-h">
<h2 id="nc-h">Why this is not a clean causal estimate</h2>
<p>One event and no control group: the 2023 enterprise cost-optimization wave and interest rates
are confounders, the level counterfactual assumes the pre-trend would have held, Google Cloud
includes Workspace, and Azure is left out of the level view because Microsoft re-defined its
segment mid-way through the post period (its own disclosed growth rate is used above instead).
This is an interrupted time series: a descriptive deviation from trend, the observational cousin
of an A/B test.</p>
<h2 id="cap-h">The capex supercycle</h2>
<p>Combined capital spending of the three parents reached <b>${cap['total'] / 1000:,.0f}B</b> in
{cap['quarter']}, {cap['yoy']:+.0f}% on a year before.</p>
</section>
<section class="bento" aria-label="Quarterly capex">
  {theme.figure_panel(fig_cap, title="Quarterly capex, Amazon, Microsoft and Alphabet", span=12,
                      sub="Firm-wide, stacked. XBRL through 2026Q1, then the cash-flow statement in each earnings release: the same line items.",
                      foot=f'Not cloud-only, and finance-lease additions are excluded; see the <a href="{theme.REPO}/blob/main/data/market_history/README.md">data README</a>.',
                      label="Stacked quarterly capital expenditure of Amazon, Microsoft and Alphabet")}
</section>
{ab_section()}"""

    html = theme.page(
        slug="analysis.html",
        title="Did ChatGPT bend the cloud revenue curve? An event study",
        description=("An interrupted time series on cloud revenue around the ChatGPT launch "
                     "with an adjustable pre-trend window, the capex supercycle from SEC filings, "
                     "and a designed A/B experiment on clearly labelled simulated data."),
        headline="Did ChatGPT bend the revenue curve?",
        lede=("The narrative says AI re-accelerated the cloud. An interrupted time series checks "
              "the claim instead of repeating it, and the answer moves with the counterfactual."),
        meta="Interrupted time series on SEC filing data · simulated A/B experiment",
        body=body, scripts=("report.js",),
    )
    theme.write("analysis.html", html)
    print(f"AWS: gap {s_aws['last_gap_pct']:+.1f}% / cum ${s_aws['cum_lift_busd']:+,.1f}B | "
          f"GCP: gap {s_gcp['last_gap_pct']:+.1f}% / cum ${s_gcp['cum_lift_busd']:+,.1f}B")


if __name__ == "__main__":
    build()
