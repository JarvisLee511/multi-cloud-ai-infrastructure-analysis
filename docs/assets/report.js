/* Live exhibits on the report pages: each reads its data from a JSON <script> the Python
 * builder wrote, and reruns the same arithmetic the builder used for the printed figures.
 *   analysis.html: the interrupted time series (refit on another pre-trend window) and the
 *                  A/B sample-size calculator (ab_experiment.required_n_per_arm).
 *   outlook.html:  the revenue forecast (refit on another window) and the AI momentum index
 *                  (re-weighted by the reader). */
(function () {
  "use strict";
  const S = window.Site;
  const { h, fmt, dot, L } = S;
  const $ = (id) => document.getElementById(id);
  const NAME = { AWS: "AWS", Azure: "Azure", GCP: "Google Cloud" };
  function data(id) {
    const el = $(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }

  /* ---------------------------------------------------------------- shared arithmetic */
  const mean = (xs) => xs.reduce((s, x) => s + x, 0) / xs.length;
  /* Least squares y = a + b·x, with R², the residuals' sample sd (ddof = 2, as numpy) and what a
   * prediction interval needs: n, the mean of x and its sum of squares. */
  function ols(xs, ys) {
    const mx = mean(xs), my = mean(ys);
    let sxy = 0, sxx = 0, syy = 0;
    xs.forEach((x, i) => { sxy += (x - mx) * (ys[i] - my); sxx += (x - mx) ** 2; syy += (ys[i] - my) ** 2; });
    const b = sxy / sxx, a = my - b * mx;
    const resid = xs.map((x, i) => ys[i] - (a + b * x));
    const rm = mean(resid);
    const ssr = resid.reduce((s, r) => s + (r - rm) ** 2, 0);
    return { a, b, r2: syy ? 1 - resid.reduce((s, r) => s + r * r, 0) / syy : 1,
      sigma: xs.length > 2 ? Math.sqrt(ssr / (xs.length - 2)) : 0, n: xs.length, mx, sxx };
  }
  /* Quarter index t = (year - 2016)·4 + quarter - 1, as the builders number it. */
  const tQuarter = (t) => (2016 + Math.floor(t / 4)) + "Q" + ((t % 4) + 1);
  const qDate = (q) => q.slice(0, 4) + "-" + String((Number(q.slice(5)) - 1) * 3 + 1).padStart(2, "0") + "-01";
  const tDate = (t) => qDate(tQuarter(t));
  /* Revenue arrives in $M, as filed; it is shown in $B. */
  const busd = (m, d = 1) => "$" + fmt.num(m / 1000, d) + "B";
  const B = (m) => m / 1000;
  const REVENUE_AXIS = () => ({ title: { text: L("revenue, $B per quarter", "每季營收（十億美元）") }, tickprefix: "$", ticksuffix: "B" });
  function tile(label, value, sub, provider, hero) {
    return h("div", { class: "stat" },
      h("p", { class: "stat__label" }, provider ? dot(provider) : null, label),
      h("p", { class: "stat__value" + (hero ? " stat__value--hero" : "") }, value),
      sub ? h("p", { class: "stat__sub", text: sub }) : null);
  }
  function eventShape(x, label) {
    return {
      shape: { type: "line", x0: x, x1: x, xref: "x", yref: "paper", y0: 0, y1: 1, line: { color: "@ink2", width: 1.5, dash: "dash" } },
      note: { x, xref: "x", yref: "paper", y: 1, yanchor: "top", xanchor: "left", xshift: 4, text: label, showarrow: false, font: { size: 11, color: "@ink2" } },
    };
  }

  /* ---------------------------------------------------------------- interrupted time series */
  function its() {
    const D = data("its-data");
    if (!D) return;
    const el = { prov: $("its-provider"), start: $("its-start"), stats: $("its-stats"), chart: $("c-its"), sub: $("its-sub") };
    const st = { p: D.series[S.state.get("its")] ? S.state.get("its") : "AWS",
      start: D.starts.includes(S.state.get("pre")) ? S.state.get("pre") : D.start };
    let last = null;

    function compute() {
      const rows = D.series[st.p];
      const pre = rows.filter((r) => r[0] >= st.start && r[0] <= D.end);
      const fit = ols(pre.map((r) => r[1]), pre.map((r) => Math.log(r[2])));
      const shown = rows.filter((r) => r[0] >= st.start).map((r) => ({ q: r[0], t: r[1], actual: r[2], cf: Math.exp(fit.a + fit.b * r[1]) }));
      const post = shown.filter((r) => qDate(r.q) > D.event);
      const end = post[post.length - 1];
      return { fit, pre, shown, post, end, cum: post.reduce((s, r) => s + r.actual - r.cf, 0) };
    }
    function render() {
      const c = last = compute();
      const name = D.names[st.p];
      el.stats.textContent = "";
      el.stats.append(
        tile(L("Gap to the trend, " + c.end.q, "與趨勢的差距，" + c.end.q), fmt.signed((c.end.actual / c.end.cf - 1) * 100, 0) + "%",
          L(name + " actual against the projected pre-trend", name + " 實際值相對於延伸的事前趨勢"), st.p, true),
        tile(L("Pre-trend growth", "事前趨勢成長率"), fmt.signed((Math.exp(c.fit.b) - 1) * 100, 1) + "%",
          L("a quarter, fitted " + st.start + " to " + D.end, "每季，以 " + st.start + " 至 " + D.end + " 配適")),
        tile(L("Cumulative gap since launch", "ChatGPT 推出後的累計差距"), (c.cum >= 0 ? "+" : "-") + busd(Math.abs(c.cum)),
          L("revenue above (+) or below (-) the trend, " + c.post[0].q + " to " + c.end.q, "營收高於（+）或低於（-）趨勢，" + c.post[0].q + " 至 " + c.end.q)),
        tile(L("Fit", "配適度"), "R² " + c.fit.r2.toFixed(3), L(c.pre.length + " quarters, log-linear", c.pre.length + " 季，對數線性")));
      el.sub.textContent = L(name + ": revenue per quarter against the trend fitted on " + st.start + "–" + D.end + " and carried forward.",
        name + "：每季營收，對照以 " + st.start + "–" + D.end + " 配適並向後延伸的趨勢。");
      S.plot(el.chart, () => {
        const ev = eventShape(D.event, "ChatGPT");
        const x = c.shown.map((r) => qDate(r.q));
        const px = c.post.map((r) => qDate(r.q));
        const endT = c.pre[c.pre.length - 1][1] + 1;
        return {
          data: [
            { type: "scatter", mode: "lines", x: px, y: c.post.map((r) => B(r.cf)), line: { width: 0 }, hoverinfo: "skip", showlegend: false },
            { type: "scatter", mode: "lines", x: px, y: c.post.map((r) => B(r.actual)), line: { width: 0 }, fill: "tonexty",
              fillcolor: S.PROVIDER_TOKEN[st.p] + "/0.16", hoverinfo: "skip", showlegend: false },
            { type: "scatter", mode: "lines", name: L("Pre-trend carried forward", "延伸的事前趨勢"), x, y: c.shown.map((r) => B(r.cf)),
              line: { color: "@ink2", width: 2, dash: "dash" }, hovertemplate: L("trend", "趨勢") + " <b>$%{y:,.1f}B</b><extra></extra>" },
            { type: "scatter", mode: "lines+markers", name: name + L(" actual", " 實際值"), x, y: c.shown.map((r) => B(r.actual)),
              line: { color: S.PROVIDER_TOKEN[st.p], width: 2 }, marker: { color: S.PROVIDER_TOKEN[st.p], size: 8, line: { color: "@panel", width: 2 } },
              hovertemplate: L("actual", "實際") + " <b>$%{y:,.1f}B</b><extra></extra>" },
          ],
          layout: {
            hovermode: "x unified", margin: { l: 8, r: 16, t: 28, b: 8 },
            xaxis: { type: "date", hoverformat: "%Y Q%q", showgrid: false },
            yaxis: REVENUE_AXIS(),
            shapes: [{ type: "rect", xref: "x", yref: "paper", x0: qDate(st.start), x1: tDate(endT), y0: 0, y1: 1,
              fillcolor: "@ink2/0.08", line: { width: 0 }, layer: "below" }, ev.shape],
            annotations: [ev.note],
          },
        };
      });
      S.refreshTables();
      S.state.set({ its: st.p === "AWS" ? null : st.p, pre: st.start === D.start ? null : st.start });
    }
    S.segSet(el.prov, st.p);
    S.segSet(el.start, st.start);
    S.seg(el.prov, (v) => { st.p = v; render(); });
    S.seg(el.start, (v) => { st.start = v; render(); });
    S.tableView($("p-its"), () => ({
      rows: last.shown.map((r) => ({ ...r, gap: (r.actual / r.cf - 1) * 100 })), sort: { key: "q", dir: -1 },
      cols: [{ key: "q", label: L("Quarter", "季度") }, { key: "actual", label: L("Actual", "實際"), num: true, fmt: (v) => busd(v, 2) },
        { key: "cf", label: L("Trend", "趨勢"), num: true, fmt: (v) => busd(v, 2) },
        { key: "gap", label: L("Gap", "差距"), num: true, fmt: (v) => fmt.signed(v, 1) + "%" }],
    }));
    render();
    S.onLang(render);
  }

  /* ---------------------------------------------------------------- A/B sample size */
  /* Inverse standard-normal CDF (Acklam), the approximation ab_experiment.py uses. */
  function zq(p) {
    const a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00];
    const b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01];
    const c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00];
    const d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00];
    const lo = 0.02425, hi = 1 - lo;
    if (p < lo) {
      const q = Math.sqrt(-2 * Math.log(p));
      return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
    }
    if (p > hi) return -zq(1 - p);
    const q = p - 0.5, r = q * q;
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
  }
  const PER_ARM = () => L("+%{x:.2f} pp → <b>%{y:,.0f}</b> per arm", "+%{x:.2f} pp → 每組 <b>%{y:,.0f}</b>");
  function nPerArm(p1, mde, alpha, power) {
    const p2 = p1 + mde, pbar = (p1 + p2) / 2;
    const num = (zq(1 - alpha / 2) * Math.sqrt(2 * pbar * (1 - pbar)) + zq(power) * Math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2;
    return Math.ceil(num / mde ** 2);
  }
  function power() {
    const el = { base: $("pw-base"), mde: $("pw-mde"), alpha: $("pw-alpha"), power: $("pw-power"), daily: $("pw-daily"), stats: $("pw-stats"), chart: $("c-power") };
    if (!el.base) return;
    const st = () => ({
      p1: Number(el.base.value) / 100, mde: Number(el.mde.value) / 100,
      alpha: Number(S.segValue(el.alpha)), power: Number(S.segValue(el.power)), daily: Number(el.daily.value),
    });
    let curve = [];
    function render() {
      const v = st();
      el.stats.textContent = "";
      const valid = v.p1 > 0 && v.mde > 0 && v.p1 + v.mde < 1 && v.daily > 0;
      if (!valid) {
        el.stats.append(h("p", { class: "empty", text: L("Baseline plus lift must stay under 100%, and every input above zero.",
          "基準轉換率加上提升幅度必須低於 100%，且每個輸入都要大於 0。") }));
        S.plot(el.chart, () => ({ empty: L("Enter a baseline and a lift that sum to under 100%.", "請輸入加總低於 100% 的基準轉換率與提升幅度。") }));
        return;
      }
      const n = nPerArm(v.p1, v.mde, v.alpha, v.power);
      el.stats.append(
        tile(L("Visitors per arm", "每組訪客數"), fmt.num(n),
          L("to detect +" + (v.mde * 100).toFixed(2) + " pp at α = " + v.alpha.toFixed(2) + ", power " + v.power.toFixed(2),
            "在 α = " + v.alpha.toFixed(2) + "、檢定力 " + v.power.toFixed(2) + " 下偵測 +" + (v.mde * 100).toFixed(2) + " pp"), null, true),
        tile(L("Both arms", "兩組合計"), fmt.num(2 * n), L("visitors in total", "總訪客數")),
        tile(L("Run time", "實驗天數"), fmt.num(Math.ceil((2 * n) / v.daily)) + L(" days", " 天"),
          L("at " + fmt.num(v.daily) + " visitors a day", "每天 " + fmt.num(v.daily) + " 位訪客")),
        tile(L("Relative lift", "相對提升"), "+" + fmt.num((v.mde / v.p1) * 100, 1) + "%",
          L("on a " + (v.p1 * 100).toFixed(1) + "% baseline", "基準轉換率 " + (v.p1 * 100).toFixed(1) + "%")));
      curve = [];
      const lo = Math.max(0.0001, v.mde / 4), hi = Math.min(1 - v.p1 - 1e-6, v.mde * 4);
      for (let i = 0; i <= 48; i++) {
        const m = lo * Math.pow(hi / lo, i / 48);
        curve.push({ mde: m * 100, n: nPerArm(v.p1, m, v.alpha, v.power) });
      }
      /* Log axis ticks on a 1-3-10 ladder, labelled 3k, 10k, 30k: no stray minor digits. */
      const nMin = Math.min(...curve.map((r) => r.n)), nMax = Math.max(...curve.map((r) => r.n));
      const ticks = [];
      for (let k = 1; k <= 9; k++) for (const m of [1, 3]) {
        const t = m * Math.pow(10, k);
        if (t >= nMin / 1.5 && t <= nMax * 1.5) ticks.push(t);
      }
      S.plot(el.chart, () => ({
        data: [
          { type: "scatter", mode: "lines", name: L("Per arm", "每組"), x: curve.map((r) => r.mde), y: curve.map((r) => r.n), line: { color: "@ink2", width: 2 },
            hovertemplate: PER_ARM() + "<extra></extra>", showlegend: false },
          { type: "scatter", mode: "markers", name: L("This test", "本次實驗"), x: [v.mde * 100], y: [n], marker: { color: "@ink", size: 10, line: { color: "@panel", width: 2 } },
            hovertemplate: PER_ARM() + "<extra>" + L("this test", "本次實驗") + "</extra>", showlegend: false },
        ],
        layout: {
          margin: { l: 8, r: 16, t: 8, b: 8 }, hovermode: "closest",
          xaxis: { title: { text: L("lift to detect, percentage points", "要偵測的提升幅度（百分點）") }, ticksuffix: " pp" },
          yaxis: { type: "log", title: { text: L("visitors per arm", "每組訪客數") }, tickvals: ticks, tickformat: "~s" },
        },
      }));
      S.refreshTables();
    }
    for (const k of ["base", "mde", "daily"]) el[k].addEventListener("input", render);
    S.seg(el.alpha, render);
    S.seg(el.power, render);
    S.tableView($("p-power"), () => ({
      rows: curve, sort: { key: "mde", dir: 1 },
      cols: [{ key: "mde", label: L("Lift, pp", "提升幅度（pp）"), num: true, fmt: (v) => v.toFixed(3) },
        { key: "n", label: L("Per arm", "每組"), num: true, fmt: (v) => fmt.num(v) }],
    }));
    render();
    S.onLang(render);
  }

  /* ---------------------------------------------------------------- revenue forecast */
  function forecast() {
    const D = data("forecast-data");
    if (!D) return;
    const el = { win: $("fc-window"), stats: $("fc-stats"), chart: $("c-forecast"), sub: $("fc-sub") };
    const P = ["AWS", "Azure", "GCP"];
    const st = { w: D.windows.includes(Number(S.state.get("fit"))) ? Number(S.state.get("fit")) : D.window };
    let last = null;

    function fitFor(p) {
      const rows = D.series[p].slice(-st.w);
      const f = ols(rows.map((r) => r[1]), rows.map((r) => Math.log(r[2])));
      const lastT = rows[rows.length - 1][1];
      const fc = [];
      for (let i = 1; i <= D.horizon; i++) {
        const t = lastT + i, point = Math.exp(f.a + f.b * t);
        /* build_outlook.half_width: scatter around the line plus the line's own uncertainty */
        const band = D.t95[f.n - 2] * f.sigma * Math.sqrt(1 + 1 / f.n + (t - f.mx) ** 2 / f.sxx);
        fc.push({ t, q: tQuarter(t), point, lo: point * Math.exp(-band), hi: point * Math.exp(band) });
      }
      return { ...f, lastT, fc };
    }
    function crossover(fits) {
      const { a: a1, b: b1 } = fits.AWS, { a: a2, b: b2 } = fits.GCP;
      if (b2 <= b1) return null;
      return tQuarter(Math.floor((a1 - a2) / (b2 - b1)));
    }
    function render() {
      const fits = {};
      for (const p of P) fits[p] = fitFor(p);
      const cross = crossover(fits);
      last = fits;
      const short = P.filter((p) => fits[p].n < st.w);
      el.sub.textContent = L("Log-linear trend on the last " + st.w + " quarters of each series" +
        (short.length ? " (" + short.map((p) => NAME[p] + " has only " + fits[p].n).join(", ") + ")" : "") + ", " + D.horizon + " quarters ahead.",
        "以各序列最近 " + st.w + " 季配適對數線性趨勢" +
        (short.length ? "（" + short.map((p) => NAME[p] + " 只有 " + fits[p].n + " 季").join("、") + "）" : "") + "，往後推估 " + D.horizon + " 季。");
      el.stats.textContent = "";
      el.stats.append(tile(L("Google Cloud passes AWS, on trend", "依趨勢，Google Cloud 超越 AWS"), cross || L("never", "不會"),
        cross ? L("where the two fitted lines cross", "兩條配適線的交會點") : L("Google's fitted growth is not above AWS's", "Google 的配適成長率沒有高於 AWS"), null, true));
      for (const p of P) {
        const f = fits[p], end = f.fc[f.fc.length - 1];
        el.stats.append(tile(NAME[p] + L(" fitted growth", " 配適成長率"), fmt.signed((Math.exp(f.b) - 1) * 100, 1) + "%",
          L("a quarter · " + busd(end.point) + " in " + end.q + " (" + busd(end.lo) + " to " + busd(end.hi) + ")",
            "每季 · " + end.q + " 為 " + busd(end.point) + "(" + busd(end.lo) + " 至 " + busd(end.hi) + ")"), p));
      }
      S.plot(el.chart, () => {
        const traces = [];
        for (const p of P) {
          const f = fits[p], color = S.PROVIDER_TOKEN[p];
          const hist = D.series[p].slice(-D.history);
          const fx = f.fc.map((r) => tDate(r.t));
          traces.push({ type: "scatter", mode: "lines", x: fx.concat(fx.slice().reverse()), y: f.fc.map((r) => B(r.hi)).concat(f.fc.map((r) => B(r.lo)).reverse()),
            fill: "toself", fillcolor: color + "/0.13", line: { width: 0 }, hoverinfo: "skip", showlegend: false, legendgroup: p, meta: { provider: p } });
          traces.push({ type: "scatter", mode: "lines", name: D.names[p], legendgroup: p, meta: { provider: p },
            x: hist.map((r) => qDate(r[0])), y: hist.map((r) => B(r[2])), line: { color, width: 2 },
            hovertemplate: D.names[p] + " <b>$%{y:,.1f}B</b><extra></extra>" });
          const lastRow = D.series[p][D.series[p].length - 1];
          traces.push({ type: "scatter", mode: "lines", name: D.names[p] + L(" trend", " 趨勢"), legendgroup: p, showlegend: false, meta: { provider: p },
            x: [qDate(lastRow[0])].concat(fx), y: [B(lastRow[2])].concat(f.fc.map((r) => B(r.point))), line: { color, width: 2, dash: "dash" },
            customdata: [[L("reported", "已公布")]].concat(f.fc.map((r) => [L("band " + busd(r.lo) + " to " + busd(r.hi), "區間 " + busd(r.lo) + " 至 " + busd(r.hi))])),
            hovertemplate: D.names[p] + L(" trend", " 趨勢") + " <b>$%{y:,.1f}B</b> · %{customdata[0]}<extra></extra>" });
        }
        return {
          data: traces,
          layout: {
            hovermode: "x unified", margin: { l: 8, r: 16, t: 28, b: 8 },
            xaxis: { type: "date", hoverformat: "%Y Q%q", showgrid: false },
            yaxis: { ...REVENUE_AXIS(), rangemode: "tozero" },
          },
        };
      });
      S.refreshTables();
      S.state.set({ fit: st.w === D.window ? null : st.w });
    }
    S.segSet(el.win, String(st.w));
    S.seg(el.win, (v) => { st.w = Number(v); render(); });
    S.tableView($("p-forecast"), () => {
      const rows = [];
      for (const p of P) for (const r of last[p].fc) rows.push({ provider: p, q: r.q, point: r.point, lo: r.lo, hi: r.hi });
      return {
        rows, sort: { key: "q", dir: 1 },
        cols: [{ key: "q", label: L("Quarter", "季度") }, { key: "provider", label: L("Provider", "供應商"), fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
          { key: "point", label: L("Trend", "趨勢"), num: true, fmt: (v) => busd(v, 2) },
          { key: "lo", label: L("Band low", "區間下限"), num: true, fmt: (v) => busd(v, 2) },
          { key: "hi", label: L("Band high", "區間上限"), num: true, fmt: (v) => busd(v, 2) }],
      };
    });
    render();
    S.onLang(render);
  }

  /* ---------------------------------------------------------------- AI momentum index */
  function momentum() {
    const D = data("momentum-data");
    if (!D) return;
    const el = { chart: $("c-momentum"), table: $("mi-table"), sub: $("mi-sub"), total: $("mi-total"), reset: $("mi-reset") };
    const sliders = D.components.map((c) => ({ c, input: $("mi-" + c.key), out: $("mi-" + c.key + "-out") }));
    let index = {};
    /* A raw value in its own unit: counts whole, prices in dollars, growth in percent. */
    function rawText(c, v) {
      if (v == null) return "—";
      if (c.unit.startsWith("$")) return fmt.usd(v, 2);
      if (c.unit.startsWith("%")) return fmt.signed(v, 1) + "%";
      return fmt.num(v, 0);
    }
    function render() {
      const w = sliders.map((s) => Number(s.input.value));
      const sum = w.reduce((a, b) => a + b, 0);
      const zero = L("Every weight is zero.", "所有權重都是 0。");
      sliders.forEach((s, i) => {
        s.out.textContent = String(w[i]);
        const share = Math.round((w[i] / sum) * 100);
        s.input.setAttribute("aria-valuetext", w[i] + (sum ? L(", " + share + "% of the index", "，占指數 " + share + "%") : ""));
      });
      el.total.textContent = sum ? L("Weights sum to " + sum + "; each counts as its share of that.", "權重合計 " + sum + "；每項依其占比計入。") : zero;
      index = {};
      for (const p of D.providers) index[p] = sum ? D.components.reduce((s, c, i) => s + c.score[p] * w[i], 0) / sum : null;
      const order = D.providers.slice().sort((a, b) => (index[b] ?? -1) - (index[a] ?? -1));
      const rest = order.slice(1).map((p) => NAME[p] + " " + fmt.num(index[p], 1));
      el.sub.textContent = sum ? L(NAME[order[0]] + " leads at " + fmt.num(index[order[0]], 1) + "; " + rest.join(", ") + ".",
        NAME[order[0]] + " 以 " + fmt.num(index[order[0]], 1) + " 領先；" + rest.join("、") + "。")
        : L("Raise a weight to score the providers.", "請調高任一權重來為供應商評分。");
      S.plot(el.chart, () => (sum ? {
        data: [{ type: "bar", orientation: "h", y: order.map((p) => NAME[p]), x: order.map((p) => index[p]),
          marker: { color: order.map((p) => S.PROVIDER_TOKEN[p]), cornerradius: 4 },
          text: order.map((p) => fmt.num(index[p], 1)), textposition: "outside", cliponaxis: false,
          textfont: { family: S.tok("font-mono"), size: 12, color: "@ink" },
          hovertemplate: "%{y} <b>%{x:.1f}</b><extra></extra>", showlegend: false }],
        layout: {
          bargap: 0.45, margin: { l: 8, r: 40, t: 8, b: 8 },
          xaxis: { range: [0, 105], title: { text: L("index, best possible = 100", "指數（滿分 = 100）") } },
          yaxis: { autorange: "reversed", showgrid: false, tickfont: { family: S.tok("font-sans"), size: 12, color: "@ink" } },
        },
      } : { empty: zero }));
      const rows = D.components.map((c, i) => ({ label: L(c.label, c.label_zh), unit: L(c.unit, c.unit_zh), share: sum ? w[i] / sum : 0, c }));
      S.table(el.table, {
        rows, free: true, caption: L("AI momentum index components, raw values and scores", "AI 動能指數的組成項目、原始值與分數"),
        cols: [{ key: "label", label: L("Component", "項目"), sortable: false, fmt: (v, r) => h("span", {}, v, h("span", { class: "sub", text: r.unit })) }]
          .concat(D.providers.map((p) => ({ key: p, num: true, sortable: false, head: h("span", { class: "th-prov" }, dot(p), NAME[p]),
            fmt: (v, r) => h("span", {}, rawText(r.c, r.c.raw[p]), h("span", { class: "sub", text: L("score ", "分數 ") + fmt.num(r.c.score[p], 0) })) })))
          .concat([{ key: "share", label: L("Weight", "權重"), num: true, sortable: false, fmt: (v) => fmt.pct(v, 0) }]),
      });
      S.refreshTables();
    }
    for (const s of sliders) s.input.addEventListener("input", render);
    el.reset.addEventListener("click", () => { for (const s of sliders) s.input.value = String(s.c.weight); render(); });
    S.tableView($("p-momentum"), () => ({
      rows: D.providers.map((p) => ({ provider: p, index: index[p] })), sort: { key: "index", dir: -1 },
      cols: [{ key: "provider", label: L("Provider", "供應商"), fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
        { key: "index", label: L("Index", "指數"), num: true, fmt: (v) => fmt.num(v, 1) }],
    }));
    render();
    S.onLang(render);
  }

  its();
  power();
  forecast();
  momentum();
})();
