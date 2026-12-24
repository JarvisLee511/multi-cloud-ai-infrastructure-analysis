"""The outlook page scores every frozen forecast against what was later reported, and its 95%
band is a prediction interval. Until 2026-12-24 the band was 1.96 times the scatter around the
line, too narrow by 1.6 times one quarter ahead and by more than 3 times at twelve."""
import json
import re
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

import build_outlook as bo
from common import DOCS_DIR


def _vintage(path):
    rows = []
    for provider, actual_q in (("AWS", ["2026Q2", "2026Q3"]), ("Azure", ["2026Q2", "2026Q3"])):
        for h, q in enumerate(actual_q, start=1):
            rows.append({"vintage": "2026Q1", "provider": provider, "basis": "x", "quarter": q, "h": h,
                         "point_musd": 100.0, "lo95_musd": 95.0, "hi95_musd": 105.0, "naive_musd": 90.0})
    pd.DataFrame(rows).to_csv(path / "forecast_vintage_2026Q1.csv", index=False)


def test_scorecard_scores_only_reported_quarters(tmp_path, monkeypatch):
    _vintage(tmp_path)
    monkeypatch.setattr(bo, "MARKET_DIR", tmp_path)
    actuals = pd.DataFrame({
        "provider": ["AWS", "AWS", "Azure"],      # Azure's segment stopped after 2026Q2
        "quarter": ["2026Q2", "2026Q3", "2026Q2"],
        "revenue_musd": [102.0, 120.0, 110.0],
    })
    html = bo.scorecard(actuals)
    assert "How the 2026Q1 forecast did" in html
    assert "<b>3 of 3</b>" in html          # model beat naive in all three scored checks
    assert "inside its 95% band in <b>1 of 3</b>" in html   # only AWS 2026Q2 (102) is in 95-105
    assert "Azure is scored on fewer quarters" in html


def test_scorecard_is_empty_until_a_vintage_quarter_is_reported(tmp_path, monkeypatch):
    _vintage(tmp_path)
    monkeypatch.setattr(bo, "MARKET_DIR", tmp_path)
    early = pd.DataFrame({"provider": ["AWS"], "quarter": ["2026Q1"], "revenue_musd": [90.0]})
    assert bo.scorecard(early) == ""


def test_t95_is_students_t():
    """The table against the density itself: 95% of Student's t lies within each value."""
    for df, t in bo.T95.items():
        x = np.linspace(0, t, 200_001)
        shape = (1 + x ** 2 / df) ** (-(df + 1) / 2)
        far = np.tan(np.linspace(0, np.pi / 2, 200_001)[:-1])          # the whole half-line
        whole = np.trapezoid((1 + far ** 2 / df) ** (-(df + 1) / 2), far)
        assert np.trapezoid(shape, x) / whole == pytest.approx(0.95, abs=3e-4), df


def test_the_band_is_the_least_squares_prediction_interval():
    t = np.arange(20, 28)
    y = 5 + 0.07 * t + np.array([.01, -.02, .015, 0, -.01, .02, -.005, -.01])
    d = pd.DataFrame({"t": t, "revenue_musd": np.exp(y),
                      "date": pd.period_range("2024Q1", periods=8, freq="Q").to_timestamp()})
    fit = bo._fit(d)
    X = np.column_stack([np.ones(8), t])
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    s2 = ((y - X @ beta) ** 2).sum() / 6
    for ahead in (28, 39):
        x0 = np.array([1, ahead])
        se = np.sqrt(s2 * (1 + x0 @ np.linalg.inv(X.T @ X) @ x0))
        assert bo.half_width(fit, ahead) == pytest.approx(2.447 * se)
    f = bo.forecast_frame(fit)
    width = np.log(f["hi"] / f["lo"])
    assert (width.diff().dropna() > 0).all()                         # less certain further out


def test_drift_grows_the_last_quarter_at_the_average_rate():
    assert bo.drift(pd.Series([100.0, 90.0, 121.0]), 2) == pytest.approx(121 * 1.1 ** 2)


def test_the_published_forecast_can_be_rebuilt_and_is_scored_both_ways():
    """The band it published and the corrected one, on the quarters it was fitted on."""
    fin = bo._fin()
    frozen = pd.read_csv(bo.MARKET_DIR / "forecast_vintage_2026Q1.csv")
    for provider, d in frozen.groupby("provider"):
        assert bo.refit_vintage(fin, provider, d) is not None, provider
    html = bo.scorecard(fin)
    assert "band redone" in html and "Drift error" in html
    restated = fin.assign(revenue_musd=fin["revenue_musd"] * np.where(fin["quarter"] == "2025Q4", 1.1, 1))
    assert bo.refit_vintage(restated, "AWS", frozen[frozen["provider"] == "AWS"]) is None


def test_the_backtest_reports_the_baseline_that_wins():
    fin = bo._fin()
    rows = bo.backtest_rows(fin)
    assert {(r["provider"], r["h"]) for r in rows} == {("AWS", 1), ("AWS", 4), ("GCP", 1), ("GCP", 4)}
    wins = sum(r["model"] < r["drift"] for r in rows)
    assert f"drift in {wins} of 4" in " ".join(bo.backtest(fin).split())


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the page's script")
def test_the_browser_refits_the_same_forecast():
    """report.js recomputes the forecast when the reader changes the window: same line, same band."""
    js = (DOCS_DIR / "assets" / "report.js").read_text(encoding="utf-8")
    ols = js[js.index("  const mean = (xs)"):js.index("  /* Quarter index t")]
    band = re.search(r"const band = (D\.t95.*?);", js)[1]
    fin = bo._fin()
    code = f"""const D = {json.dumps(bo.forecast_payload(fin))};
{ols}
const out = {{}};
for (const w of D.windows) for (const p of Object.keys(D.series)) {{
  const rows = D.series[p].slice(-w), lastT = rows[rows.length - 1][1];
  const f = ols(rows.map((r) => r[1]), rows.map((r) => Math.log(r[2])));
  out[p + w] = [];
  for (let i = 1; i <= D.horizon; i++) {{
    const t = lastT + i, point = Math.exp(f.a + f.b * t), band = {band};
    out[p + w].push([point, point * Math.exp(-band), point * Math.exp(band)]);
  }}
}}
console.log(JSON.stringify(out));"""
    got = json.loads(subprocess.run(["node", "-"], input=code, capture_output=True, text=True,
                                    check=True, encoding="utf-8").stdout)
    for window in bo.FIT_WINDOWS:
        for provider, fit in bo.fits_for(fin, window).items():
            want = bo.forecast_frame(fit)[["point", "lo", "hi"]].to_numpy()
            np.testing.assert_allclose(np.array(got[f"{provider}{window}"]), want, rtol=1e-9)


def test_azure_is_forecast_on_disclosed_azure_revenue():
    s = bo._series(bo._fin(), "Azure")
    assert s["quarter"].min() == "2024Q3"
    assert (s["provider"] == "Azure").all() and s["revenue_musd"].notna().all()
