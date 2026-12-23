/* Shared runtime for every page: theme, chart theming, table views, keyboard tabs.
 *
 * Charts never carry a literal colour. A figure names a token ("@aws", "@ink2/0.12") and this
 * file swaps in the current theme's value, so switching between the dark and light theme
 * re-draws every chart in its own palette instead of inverting one. */
(function () {
  "use strict";
  const root = document.documentElement;
  const THEME_KEY = "mcai-theme";
  const PROVIDERS = ["AWS", "Azure", "GCP"];
  const NAMES = { AWS: "AWS", Azure: "Azure", GCP: "Google Cloud" };
  const TOKENS = {
    aws: "series-aws", azure: "series-azure", gcp: "series-gcp",
    s4: "series-4", s5: "series-5", s6: "series-6", s7: "series-7",
    ink: "color-ink", ink2: "color-ink-2", muted: "color-muted", rule: "color-rule",
    axis: "color-axis", panel: "color-panel", paper: "color-paper", raised: "color-raised",
    good: "status-good", warning: "status-warning", critical: "status-critical",
  };
  const PROVIDER_TOKEN = { AWS: "@aws", Azure: "@azure", GCP: "@gcp" };

  /* ---------------------------------------------------------------- tokens */
  function tok(name) { return getComputedStyle(root).getPropertyValue("--" + name).trim(); }
  function rgba(hex, a) {
    let h = hex.replace("#", "");
    if (h.length === 3) h = h.split("").map((c) => c + c).join("");
    const n = parseInt(h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }
  function color(ref) {
    if (typeof ref !== "string" || ref[0] !== "@") return ref;
    const m = /^@([a-z0-9]+)(?:\/([0-9.]+))?$/.exec(ref);
    if (!m || !TOKENS[m[1]]) return ref;
    const hex = tok(TOKENS[m[1]]);
    return m[2] ? rgba(hex, Number(m[2])) : hex;
  }
  function resolve(v) {
    if (typeof v === "string") return color(v);
    if (Array.isArray(v)) return v.map(resolve);
    if (v && typeof v === "object") {
      const o = {};
      for (const k of Object.keys(v)) o[k] = resolve(v[k]);
      return o;
    }
    return v;
  }
  function isObj(v) { return v && typeof v === "object" && !Array.isArray(v); }
  function merge(a, b) {
    const out = { ...a };
    for (const k of Object.keys(b || {})) {
      out[k] = isObj(a[k]) && isObj(b[k]) ? merge(a[k], b[k]) : b[k];
    }
    return out;
  }

  /* ---------------------------------------------------------------- chart theme */
  function axisStyle() {
    const mono = tok("font-mono"), sans = tok("font-sans");
    return {
      gridcolor: tok("color-rule"), linecolor: tok("color-axis"), zerolinecolor: tok("color-axis"),
      zerolinewidth: 1, gridwidth: 1, showline: false, ticks: "", automargin: true,
      tickfont: { family: mono, size: 11, color: tok("color-ink-2") },
      title: { font: { family: sans, size: 12, color: tok("color-ink-2") }, standoff: 10 },
    };
  }
  function baseLayout() {
    const mono = tok("font-mono"), sans = tok("font-sans");
    return {
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: sans, size: 12, color: tok("color-ink-2") },
      margin: { l: 8, r: 12, t: 8, b: 8, pad: 4 },
      hoverlabel: {
        bgcolor: tok("color-raised"), bordercolor: tok("color-axis"), align: "left",
        font: { family: mono, size: 12, color: tok("color-ink") },
      },
      legend: {
        orientation: "h", x: 0, xanchor: "left", y: 1.0, yanchor: "bottom",
        font: { family: mono, size: 11, color: tok("color-ink-2") }, bgcolor: "rgba(0,0,0,0)",
        itemclick: "toggle", itemdoubleclick: "toggleothers",
      },
      colorway: [tok("series-aws"), tok("series-azure"), tok("series-gcp")],
      separators: ".,", dragmode: false, hovermode: "closest",
    };
  }

  const charts = new Map();
  const observed = new WeakSet();
  /* A builder with nothing to draw returns null (or {empty: "why"}): the chart keeps its frame
   * and says so. It is never purged, since purging under a pending auto-margin redraw throws. */
  function emptySpec(text) {
    return { data: [], layout: {
      xaxis: { visible: false }, yaxis: { visible: false },
      annotations: [{ text: text || "No data for this selection.", xref: "paper", yref: "paper", x: 0.5, y: 0.5,
        showarrow: false, font: { family: tok("font-mono"), size: 12, color: tok("color-muted") } }],
    } };
  }
  function draw(el) {
    const build = charts.get(el);
    if (!build || !window.Plotly) return;
    let spec = build();
    if (!spec || spec.empty) spec = emptySpec(spec && spec.empty);
    const ax = axisStyle();
    const layout = merge(baseLayout(), resolve(spec.layout || {}));
    for (const k of Object.keys(layout)) {
      if (/^[xy]axis\d*$/.test(k)) layout[k] = merge(ax, layout[k]);
    }
    if (!layout.xaxis) layout.xaxis = ax;
    if (!layout.yaxis) layout.yaxis = ax;
    const config = { displayModeBar: false, responsive: true, scrollZoom: false, ...(spec.config || {}) };
    window.Plotly.react(el, resolve(spec.data), layout, config);
    if (!observed.has(el) && "ResizeObserver" in window) {
      observed.add(el);
      new ResizeObserver(() => { if (el.offsetParent) window.Plotly.Plots.resize(el); }).observe(el);
    }
  }
  function plot(el, build) {
    if (!el) return;
    charts.set(el, build);
    draw(el);
  }
  function redrawAll() { for (const el of charts.keys()) draw(el); }

  /* ---------------------------------------------------------------- theme toggle */
  function setTheme(t) {
    root.dataset.theme = t;
    try { localStorage.setItem(THEME_KEY, t); } catch (e) { /* private mode */ }
    const btn = document.querySelector("[data-theme-toggle]");
    if (btn) btn.setAttribute("aria-pressed", String(t === "light"));
    redrawAll();
  }

  /* ---------------------------------------------------------------- formatting */
  const fmt = {
    usd(v, d = 2) {
      if (v == null || Number.isNaN(v)) return "—";
      return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    },
    money(v) {
      if (v == null || Number.isNaN(v)) return "—";
      const a = Math.abs(v);
      if (a >= 1e6) return "$" + (v / 1e6).toFixed(2) + "M";
      if (a >= 1e4) return "$" + (v / 1e3).toFixed(1) + "K";
      return fmt.usd(v, a >= 100 ? 0 : 2);
    },
    pct(v, d = 0) { return v == null || Number.isNaN(v) ? "—" : (v * 100).toFixed(d) + "%"; },
    signed(v, d = 1) { return v == null || Number.isNaN(v) ? "—" : (v > 0 ? "+" : "") + v.toFixed(d); },
    num(v, d = 0) {
      return v == null || Number.isNaN(v) ? "—"
        : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    },
  };

  /* ---------------------------------------------------------------- DOM helpers */
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) {
      if (c == null || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }
  function dot(provider) { return h("span", { class: "pdot pdot--" + provider, "aria-hidden": "true" }); }

  /* Column tables from export_data.py -> arrays of objects. */
  function objects(t) {
    if (!t || !t.rows) return [];
    return t.rows.map((r) => { const o = {}; t.cols.forEach((c, i) => { o[c] = r[i]; }); return o; });
  }
  async function load(name) {
    const res = await fetch(new URL("data/" + name + ".json", document.baseURI), { cache: "no-cache" });
    if (!res.ok) throw new Error(name + ".json: HTTP " + res.status);
    return res.json();
  }

  /* Segmented control: buttons[data-value] with aria-pressed. */
  function seg(group, onChange) {
    group.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-value]");
      if (!b || b.disabled || !group.contains(b)) return;
      for (const x of group.querySelectorAll("button[data-value]")) {
        x.setAttribute("aria-pressed", String(x === b));
      }
      onChange(b.dataset.value);
    });
  }
  function segValue(group) {
    const b = group.querySelector('button[aria-pressed="true"]');
    return b ? b.dataset.value : null;
  }
  function segSet(group, value) {
    for (const x of group.querySelectorAll("button[data-value]")) {
      x.setAttribute("aria-pressed", String(x.dataset.value === value));
    }
  }

  /* URL state, so a filtered view can be shared as a link. */
  const state = {
    get(key, fallback) { return new URLSearchParams(location.search).get(key) ?? fallback; },
    set(values) {
      const q = new URLSearchParams(location.search);
      for (const [k, v] of Object.entries(values)) {
        if (v == null || v === "") q.delete(k); else q.set(k, v);
      }
      const s = q.toString();
      history.replaceState(null, "", location.pathname + (s ? "?" + s : "") + location.hash);
    },
  };

  /* ---------------------------------------------------------------- sortable tables
   * spec: {cols: [{key, label, num, fmt(v,row) -> string|Node, sort(row) -> value, head: Node}],
   *        rows: [obj], sort: {key, dir}, rowAttrs(row) -> attrs, caption} */
  function table(container, spec) {
    container.textContent = "";
    let sort = spec.sort || null;
    const wrap = h("div", { class: "tablewrap" + (spec.free ? " tablewrap--free" : "") });
    const tbl = h("table", { class: "dt" });
    if (spec.caption) tbl.append(h("caption", { class: "sr-only", text: spec.caption }));
    const thead = h("thead");
    const tbody = h("tbody");
    tbl.append(thead, tbody);
    wrap.append(tbl);
    container.append(wrap);

    function value(col, row) { return col.sort ? col.sort(row) : row[col.key]; }
    function render() {
      thead.textContent = "";
      const tr = h("tr");
      for (const col of spec.cols) {
        const th = h("th", { class: col.num ? "num" : null, scope: "col" });
        const label = col.head || col.label;
        if (col.sortable === false) th.append(label);
        else {
          if (sort && sort.key === col.key) th.setAttribute("aria-sort", sort.dir > 0 ? "ascending" : "descending");
          th.append(h("button", { type: "button", class: "sortbtn", onclick: () => {
            sort = sort && sort.key === col.key ? { key: col.key, dir: -sort.dir } : { key: col.key, dir: col.num ? 1 : 1 };
            render();
          } }, label));
        }
        tr.append(th);
      }
      thead.append(tr);
      let rows = spec.rows.slice();
      if (sort) {
        const col = spec.cols.find((c) => c.key === sort.key) || { key: sort.key };
        {
          rows.sort((a, b) => {
            const x = value(col, a), y = value(col, b);
            if (x == null && y == null) return 0;
            if (x == null) return 1;
            if (y == null) return -1;
            return (typeof x === "string" ? x.localeCompare(y) : x - y) * sort.dir;
          });
        }
      }
      tbody.textContent = "";
      for (const row of rows) {
        const r = h("tr", spec.rowAttrs ? spec.rowAttrs(row) : {});
        for (const col of spec.cols) {
          const v = row[col.key];
          const out = col.fmt ? col.fmt(v, row) : (v == null ? "—" : String(v));
          const td = h("td", { class: [col.num ? "num" : "", col.cls ? col.cls(row) : ""].join(" ").trim() || null });
          td.append(out instanceof Node ? out : document.createTextNode(out));
          r.append(td);
        }
        tbody.append(r);
      }
      if (!rows.length) {
        tbody.append(h("tr", {}, h("td", { colspan: String(spec.cols.length), class: "dash", text: spec.empty || "No rows for this selection." })));
      }
    }
    render();
    return { rerender: render };
  }

  /* ---------------------------------------------------------------- table views
   * A panel with [data-view] flips between its chart and a table of the same numbers. */
  const tableBuilders = new Map();
  function tableView(panel, build) {
    if (!panel) return;
    tableBuilders.set(panel, build);
    const btn = panel.querySelector("[data-toggle-view]");
    if (btn && !btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.addEventListener("click", () => {
        const toTable = panel.dataset.view !== "table";
        panel.dataset.view = toTable ? "table" : "chart";
        btn.setAttribute("aria-pressed", String(toTable));
        if (toTable) fillTable(panel);
        else panel.querySelectorAll(".chart").forEach((c) => window.Plotly && window.Plotly.Plots.resize(c));
      });
    }
    if (panel.dataset.view === "table") fillTable(panel);
  }
  function fillTable(panel) {
    const build = tableBuilders.get(panel);
    let box = panel.querySelector(".tableview");
    if (!box) { box = h("div", { class: "tableview" }); panel.querySelector(".panel__body").append(box); }
    if (build) table(box, build());
  }
  function refreshTables() {
    for (const panel of tableBuilders.keys()) if (panel.dataset.view === "table") fillTable(panel);
  }

  /* A table from a figure's own traces: one row per x value, one column per named, visible
   * series. layout.meta.xformat "quarter" prints dates as "2026 Q3". */
  function figureTable(fig) {
    const traces = (fig.data || []).filter((t) => t.name && t.visible !== false && Array.isArray(t.x) && Array.isArray(t.y));
    const keys = [];
    const rows = new Map();
    const horizontal = traces.some((t) => t.orientation === "h");
    /* A date range set by the page filter narrows the table the way it narrows the chart. */
    const xa = (fig.layout && fig.layout.xaxis) || {};
    const from = !horizontal && xa.type === "date" && xa.autorange === false && Array.isArray(xa.range) ? String(xa.range[0]) : null;
    for (const t of traces) {
      const cats = horizontal ? t.y : t.x;
      const vals = horizontal ? t.x : t.y;
      const key = t.name;
      cats.forEach((c, i) => {
        if (c == null || (from && String(c) < from)) return;
        if (!keys.includes(key)) keys.push(key);
        const id = String(c);
        if (!rows.has(id)) rows.set(id, { _x: c });
        if (vals[i] != null) rows.get(id)[key] = vals[i];
      });
    }
    const quarterly = fig.layout && fig.layout.meta && fig.layout.meta.xformat === "quarter";
    const label = (fig.layout && fig.layout.meta && fig.layout.meta.xlabel) || (horizontal ? "Category" : "Date");
    const cols = [{ key: "_x", label, sort: (r) => r._x, fmt: (v) => {
      const s = String(v);
      if (!/^\d{4}-\d{2}-\d{2}/.test(s)) return s;
      return quarterly ? s.slice(0, 4) + " Q" + (Math.floor((Number(s.slice(5, 7)) - 1) / 3) + 1) : s.slice(0, 10);
    } }].concat(keys.map((k) => ({ key: k, label: k, num: true, fmt: (v) => v == null ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: 2 }) })));
    return { cols, rows: Array.from(rows.values()), sort: { key: "_x", dir: horizontal ? 1 : -1 } };
  }

  /* ---------------------------------------------------------------- figures built in Python
   * <div class="chart" id="f1"></div><script type="application/json" data-fig-for="f1">…</script>
   * Pages with a [data-page-filter] row can hide providers and narrow the date range. */
  const pageFilter = { providers: new Set(PROVIDERS), from: null, meta: {} };
  function hydrateFigures() {
    for (const s of document.querySelectorAll("script[data-fig-for]")) {
      const el = document.getElementById(s.dataset.figFor);
      if (!el) continue;
      const fig = JSON.parse(s.textContent);
      plot(el, () => applyPageFilter(fig));
      const panel = el.closest(".panel");
      if (panel) tableView(panel, () => figureTable(applyPageFilter(fig)));
    }
  }
  function hiddenByFilter(t) {
    const m = t.meta || {};
    if (m.provider && !pageFilter.providers.has(m.provider)) return true;
    for (const [k, v] of Object.entries(pageFilter.meta)) if (m[k] != null && String(m[k]) !== v) return true;
    return false;
  }
  function applyPageFilter(fig) {
    const data = fig.data.map((t) => (hiddenByFilter(t) ? { ...t, visible: false } : t));
    const layout = { ...(fig.layout || {}) };
    if (pageFilter.from && layout.xaxis && layout.xaxis.type === "date") {
      const end = fig.layout.xaxis.range ? fig.layout.xaxis.range[1] : null;
      layout.xaxis = { ...layout.xaxis, range: [pageFilter.from, end || lastX(fig)], autorange: false };
    }
    return { ...fig, data, layout };
  }
  function lastX(fig) {
    let last = null;
    for (const t of fig.data) for (const x of t.x || []) if (x != null && (last == null || x > last)) last = x;
    if (!last) return null;
    const d = new Date(last);
    d.setMonth(d.getMonth() + 3);
    return d.toISOString().slice(0, 10);
  }
  /* Blocks marked data-when="year=2024" show only while that choice is selected. */
  function applyWhen() {
    for (const el of document.querySelectorAll("[data-when]")) {
      const [k, v] = el.dataset.when.split("=");
      el.hidden = pageFilter.meta[k] != null && pageFilter.meta[k] !== v;
    }
  }
  function bindPageFilter() {
    const form = document.querySelector("[data-page-filter]");
    if (!form) return;
    for (const b of form.querySelectorAll('button[data-meta][aria-pressed="true"]')) pageFilter.meta[b.dataset.meta] = b.dataset.value;
    applyWhen();
    form.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.meta) {
        for (const x of form.querySelectorAll('button[data-meta="' + b.dataset.meta + '"]')) x.setAttribute("aria-pressed", String(x === b));
        pageFilter.meta[b.dataset.meta] = b.dataset.value;
        applyWhen();
      } else if (b.dataset.provider) {
        const on = b.getAttribute("aria-pressed") !== "true";
        const pressed = form.querySelectorAll('button[data-provider][aria-pressed="true"]').length;
        if (!on && pressed <= 1) return; // keep at least one provider
        b.setAttribute("aria-pressed", String(on));
        if (on) pageFilter.providers.add(b.dataset.provider); else pageFilter.providers.delete(b.dataset.provider);
      } else if ("from" in b.dataset) {
        for (const x of form.querySelectorAll("button[data-from]")) x.setAttribute("aria-pressed", String(x === b));
        pageFilter.from = b.dataset.from || null;
      } else return;
      redrawAll();
      refreshTables();
    });
  }

  /* ---------------------------------------------------------------- keyboard tabs */
  function bindKeys() {
    document.addEventListener("keydown", (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const t = e.target;
      if (t && (t.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName))) return;
      const tab = document.querySelector('.tab[data-key="' + e.key + '"]');
      if (tab && tab.getAttribute("aria-current") !== "page") location.href = tab.href;
    });
  }

  function init() {
    const btn = document.querySelector("[data-theme-toggle]");
    if (btn) {
      btn.setAttribute("aria-pressed", String(root.dataset.theme === "light"));
      btn.addEventListener("click", () => setTheme(root.dataset.theme === "light" ? "dark" : "light"));
    }
    bindKeys();
    bindPageFilter();
    hydrateFigures();
  }

  window.Site = {
    PROVIDERS, NAMES, PROVIDER_TOKEN, tok, color, plot, redrawAll, fmt, h, dot, objects, load,
    seg, segValue, segSet, state, table, tableView, refreshTables, figureTable,
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
