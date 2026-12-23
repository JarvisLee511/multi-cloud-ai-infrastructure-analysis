/* Which way GPU prices are moving (trends.html).
 * Section 1, scoped by accelerator and price type: the chained index, the naive median it
 * replaces, how often list prices change, and each machine class's floor week by week.
 * Section 2, scoped by event kind and cloud: launches and exits seen in the snapshots. */
(function () {
  "use strict";
  const S = window.Site;
  const { h, fmt, dot } = S;
  const P = S.PROVIDERS;
  const NAME = { AWS: "AWS", Azure: "Azure", GCP: "Google" };
  const LAUNCH = new Set(["model launch", "region launch", "model reaches region"]);
  const $ = (id) => document.getElementById(id);
  const el = {
    model: $("f-model"), ptype: $("f-ptype"), kpis: $("t-kpis"), index: $("c-index"),
    naive: $("c-naive"), changed: $("c-changed"), changedSub: $("changed-sub"), floors: $("c-floors"),
    kind: $("f-kind"), tprov: $("f-tprov"), timeline: $("c-timeline"), tlSub: $("tl-sub"), tlList: $("tl-list"),
  };
  const st = { model: "all", type: "ondemand", kind: "", prov: "" };
  let D = null;

  const shortLabel = (c) => {
    const out = [];
    for (const w of c.label.split(" ")) { if (/^[a-z]+$/.test(w)) break; out.push(w); }
    return out.join(" ");
  };

  function prepare(raw) {
    const index = S.objects(raw.index);
    const weeks = Array.from(new Set(index.map((r) => r.week_of))).sort();
    return {
      raw, weeks, index,
      history: S.objects(raw.class_history),
      timeline: S.objects(raw.timeline),
      classes: raw.classes,
    };
  }
  /* One cloud's weeks for the selected accelerator and price type. A week the cloud was not
   * collected has no row: the chained step runs between the two collected weeks around it, so
   * the line is drawn straight across. */
  function series(p) {
    return D.index.filter((r) => r.model === st.model && r.price_type === st.type && r.provider === p && r.index != null);
  }

  /* ---------------------------------------------------------------- figures */
  function renderKpis() {
    el.kpis.textContent = "";
    let changed = 0, matched = 0, week = null;
    const last = {};
    for (const p of P) {
      const rows = series(p);
      if (!rows.length) continue;
      const r = rows[rows.length - 1];
      last[p] = { r, prev: rows.length > 1 ? rows[rows.length - 2] : null };
      if (r.matched) { changed += r.changed; matched += r.matched; }
      if (!week || r.week_of > week) week = r.week_of;
    }
    const what = (st.model === "all" ? "GPU" : st.model) + " " + (st.type === "spot" ? "spot" : "on-demand");
    el.kpis.append(h("div", { class: "stat" },
      h("p", { class: "stat__label", text: what + " list prices that changed in each cloud's latest week" }),
      h("p", { class: "stat__value stat__value--hero" }, fmt.num(changed), h("span", { class: "stat__unit", text: " of " + fmt.num(matched) })),
      h("p", { class: "stat__sub", text: matched ? fmt.pct(changed / matched, 1) + " of the prices listed in both that week and the one before" : "No price was listed in two weeks running" })));
    for (const p of P) {
      const o = last[p];
      const step = o && o.prev ? (o.r.index / o.prev.index - 1) * 100 : null;
      el.kpis.append(h("div", { class: "stat" },
        h("p", { class: "stat__label" }, dot(p), NAME[p] + " index"),
        h("p", { class: "stat__value" }, o ? fmt.num(o.r.index, 2) : "—"),
        h("p", { class: "stat__sub", text: !o ? "Not sold at this price type" : step == null ? "first week of data" : fmt.signed(step, 2) + "% vs week of " + o.prev.week_of }),
        h("p", { class: "stat__sub", text: o ? "naive median: " + fmt.num(o.r.naive_index, 1) + " · week of " + o.r.week_of : "" })));
    }
  }

  /* An index axis always spans at least 4 points around 100: left to autorange, a 0.02% move
   * fills the plot and reads as a crash. */
  function indexRange(values, span = 4) {
    const v = values.filter((x) => x != null);
    let lo = Math.min(100, ...v), hi = Math.max(100, ...v);
    if (hi - lo < span) { const mid = (hi + lo) / 2; lo = mid - span / 2; hi = mid + span / 2; }
    const pad = (hi - lo) * 0.08;
    return [lo - pad, hi + pad];
  }

  function drawIndex() {
    S.plot(el.index, () => {
      const data = P.map((p) => {
        const s = series(p);
        return {
          type: "scatter", mode: "lines", name: NAME[p], meta: { provider: p },
          x: s.map((r) => r.week_of), y: s.map((r) => r.index),
          customdata: s.map((r) => [r.matched == null ? "first week" : fmt.num(r.changed) + " of " + fmt.num(r.matched) + " changed"]),
          line: { color: S.PROVIDER_TOKEN[p], width: 2 },
          hovertemplate: NAME[p] + " <b>%{y:.2f}</b> · %{customdata[0]}<extra></extra>",
        };
      });
      return {
        data,
        layout: {
          hovermode: "x unified", margin: { l: 8, r: 16, t: 28, b: 8 },
          xaxis: { type: "date", showgrid: false, hoverformat: "week of %Y-%m-%d" },
          yaxis: { title: { text: "index, first week = 100" }, range: indexRange(data.flatMap((t) => t.y)) },
          shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 100, y1: 100, line: { color: "@ink2", width: 1.5, dash: "dash" } }],
        },
      };
    });
  }

  function drawNaive() {
    S.plot(el.naive, () => {
      const data = [], annotations = [];
      const layout = { hovermode: "x unified", showlegend: false, margin: { l: 8, r: 12, t: 8, b: 8 } };
      P.forEach((p, i) => {
        const s = series(p);
        const ax = i === 0 ? "" : String(i + 1);
        const top = 1 - i / 3, bottom = top - 1 / 3 + 0.07;
        layout["yaxis" + ax] = { domain: [bottom, top - 0.02], anchor: "x" + ax, nticks: 4,
          range: indexRange(s.map((r) => r.index).concat(s.map((r) => r.naive_index))) };
        layout["xaxis" + ax] = { anchor: "y" + ax, type: "date", showticklabels: i === 2, showgrid: false, matches: i ? "x" : undefined };
        data.push({ type: "scatter", mode: "lines", name: NAME[p] + " chained", xaxis: "x" + ax, yaxis: "y" + ax, connectgaps: false,
          x: s.map((r) => r.week_of), y: s.map((r) => r.index), line: { color: S.PROVIDER_TOKEN[p], width: 2 },
          hovertemplate: "chained %{y:.1f}<extra>" + NAME[p] + "</extra>" });
        data.push({ type: "scatter", mode: "lines", name: NAME[p] + " naive median", xaxis: "x" + ax, yaxis: "y" + ax, connectgaps: false,
          x: s.map((r) => r.week_of), y: s.map((r) => r.naive_index), line: { color: "@ink2", width: 1.5 },
          hovertemplate: "naive %{y:.1f}<extra>" + NAME[p] + "</extra>" });
        annotations.push({ text: NAME[p], xref: "paper", yref: "y" + ax + " domain", x: 0, y: 1.02, xanchor: "left", yanchor: "bottom",
          showarrow: false, font: { family: S.tok("font-mono"), size: 11, color: "@ink" } });
      });
      layout.annotations = annotations;
      return { data, layout };
    });
  }

  function drawChanged() {
    const counts = P.map((p) => {
      const s = series(p).filter((r) => r.matched);
      return { p, weeks: s.length, moved: s.filter((r) => r.changed > 0).length };
    }).filter((c) => c.weeks);
    el.changedSub.textContent = counts.length
      ? "Weeks with any change: " + counts.map((c) => NAME[c.p] + " " + c.moved + " of " + c.weeks).join(" · ") + "."
      : "No price was listed in two weeks running.";
    S.plot(el.changed, () => ({
      data: P.map((p) => {
        const s = series(p).filter((r) => r.matched);
        return {
          type: "bar", name: NAME[p], meta: { provider: p }, x: s.map((r) => r.week_of),
          y: s.map((r) => (r.matched ? (r.changed / r.matched) * 100 : null)),
          customdata: s.map((r) => [fmt.num(r.changed), fmt.num(r.matched)]),
          marker: { color: S.PROVIDER_TOKEN[p], cornerradius: 2 },
          hovertemplate: NAME[p] + " <b>%{y:.1f}%</b> · %{customdata[0]} of %{customdata[1]}<extra></extra>",
        };
      }),
      layout: {
        barmode: "group", bargap: 0.25, bargroupgap: 0.1, hovermode: "x unified",
        margin: { l: 8, r: 12, t: 28, b: 8 },
        xaxis: { type: "date", showgrid: false, hoverformat: "week of %Y-%m-%d" },
        yaxis: { ticksuffix: "%", rangemode: "tozero", title: { text: "changed" } },
      },
    }));
  }

  function drawFloors() {
    el.floors.textContent = "";
    const list = D.classes.filter((c) => st.model === "all" || c.model === st.model);
    const grid = h("div", { class: "multiples" });
    el.floors.append(h("p", { class: "legend" }, P.map((p) => h("span", {}, dot(p), NAME[p]))), grid);
    for (const c of list) {
      const box = h("div", { class: "multiple" });
      const title = h("p", { class: "multiple__title", text: shortLabel(c) });
      const chart = h("div", { class: "chart chart--mini", role: "img", "aria-label": "Cheapest " + c.label + " per GPU-hour by week and cloud" });
      box.append(title, chart);
      grid.append(box);
      S.plot(chart, () => ({
        data: P.map((p) => {
          const s = D.history.filter((r) => r.class_id === c.id && r.provider === p && r.price_type === st.type)
            .sort((a, b) => (a.week_of < b.week_of ? -1 : 1));
          return {
            type: "scatter", mode: "lines", name: NAME[p], meta: { provider: p }, showlegend: false,
            x: s.map((r) => r.week_of), y: s.map((r) => r.floor), line: { color: S.PROVIDER_TOKEN[p], width: 2 },
            hovertemplate: NAME[p] + " <b>$%{y:.2f}</b><extra></extra>",
          };
        }),
        layout: {
          hovermode: "x unified", margin: { l: 4, r: 8, t: 4, b: 4 },
          xaxis: { type: "date", showgrid: false, nticks: 3, hoverformat: "week of %Y-%m-%d" },
          yaxis: { tickprefix: "$", nticks: 4, rangemode: "tozero" },
        },
      }));
    }
    if (!list.length) el.floors.append(h("p", { class: "empty", text: "No machine class uses this accelerator." }));
  }

  /* ---------------------------------------------------------------- timeline */
  function events() {
    return D.timeline.filter((e) => (!st.prov || e.provider === st.prov)
      && (!st.kind || (st.kind === "launch" ? LAUNCH.has(e.kind) : !LAUNCH.has(e.kind))));
  }
  function drawTimeline() {
    const ev = events();
    const launches = ev.filter((e) => LAUNCH.has(e.kind)).length;
    el.tlSub.textContent = ev.length
      ? `${ev.length} events: ${launches} launches, ${ev.length - launches} exits, since ${D.weeks[0]}`
      : "No events for this selection.";
    S.plot(el.timeline, () => {
      const groups = new Map();
      for (const e of ev) {
        const up = LAUNCH.has(e.kind);
        const k = e.week_of + "|" + e.provider + "|" + up;
        if (!groups.has(k)) groups.set(k, { week: e.week_of, p: e.provider, up, items: [] });
        groups.get(k).items.push(e.subject);
      }
      const gs = Array.from(groups.values());
      return {
        data: P.map((p, i) => {
          const rows = gs.filter((g) => g.p === p);
          return {
            type: "scatter", mode: "markers", name: NAME[p], meta: { provider: p },
            x: rows.map((g) => g.week), y: rows.map((g) => i + (g.up ? 0.15 : -0.15)),
            marker: {
              color: S.PROVIDER_TOKEN[p], symbol: rows.map((g) => (g.up ? "triangle-up" : "triangle-down")),
              size: rows.map((g) => Math.min(26, 12 + 3 * Math.sqrt(g.items.length - 1))),
              line: { color: "@panel", width: 2 },
            },
            customdata: rows.map((g) => [g.items.length, g.items.length === 1 ? "event" : "events",
              g.items.slice(0, 8).join("<br>") + (g.items.length > 8 ? "<br>+" + (g.items.length - 8) + " more" : "")]),
            hovertemplate: NAME[p] + " · %{customdata[0]} " + "%{customdata[1]}<br>%{customdata[2]}<extra></extra>",
            showlegend: false,
          };
        }),
        layout: {
          margin: { l: 8, r: 16, t: 8, b: 8 },
          xaxis: { type: "date", range: [shift(D.weeks[0], -6), shift(D.weeks[D.weeks.length - 1], 6)], hoverformat: "week of %Y-%m-%d" },
          yaxis: { tickvals: [0, 1, 2], ticktext: P.map((p) => NAME[p]), range: [-0.6, 2.6], zeroline: false,
            tickfont: { family: S.tok("font-sans"), size: 12 } },
        },
      };
    });
    el.tlList.textContent = "";
    for (const e of ev) {
      const [what, rest] = describe(e);
      el.tlList.append(h("li", {},
        h("time", { datetime: e.week_of, text: e.week_of }),
        h("span", { class: "th-prov" }, dot(e.provider), NAME[e.provider]),
        h("span", {}, h("span", { class: "kind", "aria-hidden": "true", text: LAUNCH.has(e.kind) ? "▲ " : "▼ " }), h("b", { text: what }), rest)));
    }
    if (!ev.length) el.tlList.append(h("li", { class: "dash", text: "No events for this selection." }));
  }
  function shift(day, days) {
    const d = new Date(day + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + days);
    return d.toISOString().slice(0, 10);
  }
  /* "H100 @ af-south-1" + "model reaches region" -> ["H100", " reaches af-south-1"] */
  function describe(e) {
    const [a, b] = e.subject.split(" @ ");
    switch (e.kind) {
      case "model launch": return [a, " first listed"];
      case "model exit": return [a, " last listed"];
      case "region launch": return [a, " starts selling GPUs"];
      case "region exit": return [a, " last sold GPUs"];
      case "model reaches region": return [a, " reaches " + b];
      case "model leaves region": return [a, " last listed in " + b];
      default: return [e.subject, " " + e.kind];
    }
  }

  /* ---------------------------------------------------------------- tables */
  function bindTables() {
    const weekCol = { key: "week_of", label: "Week of" };
    const provCols = (key, f) => P.map((p) => ({ key: p, label: NAME[p], num: true, fmt: (v) => (v == null ? "—" : f(v)) }));
    const wide = (pick) => D.weeks.map((w) => {
      const row = { week_of: w };
      for (const p of P) { const r = series(p).find((x) => x.week_of === w); row[p] = r ? pick(r) : null; }
      return row;
    });
    S.tableView($("p-index"), () => ({ cols: [weekCol].concat(provCols("index", (v) => fmt.num(v, 2))), rows: wide((r) => r.index), sort: { key: "week_of", dir: -1 } }));
    S.tableView($("p-naive"), () => ({ cols: [weekCol].concat(provCols("naive", (v) => fmt.num(v, 2))), rows: wide((r) => r.naive_index), sort: { key: "week_of", dir: -1 } }));
    S.tableView($("p-changed"), () => ({ cols: [weekCol].concat(provCols("changed", (v) => v)),
      rows: wide((r) => (r.matched ? fmt.num(r.changed) + " / " + fmt.num(r.matched) : null)), sort: { key: "week_of", dir: -1 } }));
    S.tableView($("p-floors"), () => {
      const list = D.classes.filter((c) => st.model === "all" || c.model === st.model);
      const rows = D.history.filter((r) => r.price_type === st.type && list.some((c) => c.id === r.class_id))
        .map((r) => ({ ...r, label: shortLabel(list.find((c) => c.id === r.class_id)) }));
      return {
        rows, sort: { key: "week_of", dir: -1 },
        cols: [weekCol, { key: "label", label: "Class" },
          { key: "provider", label: "Cloud", fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
          { key: "floor", label: "Floor", num: true, fmt: (v) => fmt.usd(v) },
          { key: "median", label: "Median", num: true, fmt: (v) => fmt.usd(v) },
          { key: "regions", label: "Regions", num: true }],
      };
    });
    S.tableView($("p-timeline"), () => ({
      rows: events(), sort: { key: "week_of", dir: -1 },
      cols: [weekCol, { key: "provider", label: "Cloud", fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
        { key: "kind", label: "Event" }, { key: "subject", label: "What" }],
    }));
  }

  function renderIndex() {
    renderKpis(); drawIndex(); drawNaive(); drawChanged(); drawFloors();
    S.refreshTables();
    S.state.set({ model: st.model === "all" ? null : st.model, type: st.type === "ondemand" ? null : st.type,
      kind: st.kind || null, cloud: st.prov || null });
  }
  function renderTimeline() {
    drawTimeline();
    S.refreshTables();
    S.state.set({ kind: st.kind || null, cloud: st.prov || null });
  }

  async function start() {
    try {
      D = prepare(await S.load("gpu"));
    } catch (e) {
      el.kpis.append(h("p", { class: "empty", text: "The price data did not load (" + e.message + "). Reload to try again." }));
      return;
    }
    const models = Array.from(el.model.options).map((o) => o.value);
    st.model = models.includes(S.state.get("model")) ? S.state.get("model") : "all";
    st.type = S.state.get("type") === "spot" ? "spot" : "ondemand";
    st.kind = ["launch", "exit"].includes(S.state.get("kind")) ? S.state.get("kind") : "";
    st.prov = P.includes(S.state.get("cloud")) ? S.state.get("cloud") : "";
    el.model.value = st.model;
    S.segSet(el.ptype, st.type);
    S.segSet(el.kind, st.kind);
    S.segSet(el.tprov, st.prov);
    el.model.addEventListener("change", () => { st.model = el.model.value; renderIndex(); });
    S.seg(el.ptype, (v) => { st.type = v; renderIndex(); });
    S.seg(el.kind, (v) => { st.kind = v; renderTimeline(); });
    S.seg(el.tprov, (v) => { st.prov = v; renderTimeline(); });
    bindTables();
    renderIndex();
    renderTimeline();
  }
  start();
})();
