/* Which way GPU prices are moving (trends.html).
 * Section 1, scoped by accelerator and price type: the chained index, the naive median it
 * replaces, how often list prices change, and each machine class's floor week by week.
 * Section 2, scoped by event kind and cloud: launches and exits seen in the snapshots. */
(function () {
  "use strict";
  const S = window.Site;
  const { h, fmt, dot, L } = S;
  const P = S.PROVIDERS;
  const NAME = { AWS: "AWS", Azure: "Azure", GCP: "Google" };
  const LAUNCH = new Set(["model launch", "region launch", "model reaches region"]);
  const KIND_ZH = {
    "model launch": "型號上架", "model exit": "型號下架",
    "region launch": "區域開始販售", "region exit": "區域停止販售",
    "model reaches region": "型號進駐區域", "model leaves region": "型號撤出區域",
  };
  const WEEK = () => L("week of %Y-%m-%d", "%Y-%m-%d 當週");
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
    const gpu = st.model === "all" ? "GPU" : st.model;
    const what = gpu + " " + (st.type === "spot" ? L("spot", "Spot") : L("on-demand", "隨需"));
    el.kpis.append(h("div", { class: "stat" },
      h("p", { class: "stat__label", text: L(what + " list prices that changed in each cloud's latest week",
        "各雲端最新一週有變動的 " + what + "牌價") }), // spaced() adds the gap after "Spot"
      h("p", { class: "stat__value stat__value--hero" }, fmt.num(changed),
        h("span", { class: "stat__unit", text: L(" of " + fmt.num(matched), " / " + fmt.num(matched)) })),
      h("p", { class: "stat__sub", text: matched
        ? L(fmt.pct(changed / matched, 1) + " of the prices listed in both that week and the one before",
          "占該週與前一週都有列出的價格的 " + fmt.pct(changed / matched, 1))
        : L("No price was listed in two weeks running", "沒有連續兩週都有列出的價格") })));
    for (const p of P) {
      const o = last[p];
      const step = o && o.prev ? (o.r.index / o.prev.index - 1) * 100 : null;
      el.kpis.append(h("div", { class: "stat" },
        h("p", { class: "stat__label" }, dot(p), NAME[p] + L(" index", " 指數")),
        h("p", { class: "stat__value" }, o ? fmt.num(o.r.index, 2) : "—"),
        h("p", { class: "stat__sub", text: !o ? L("Not sold at this price type", "這個價格類型沒有販售")
          : step == null ? L("first week of data", "資料的第一週")
          : L(fmt.signed(step, 2) + "% vs week of " + o.prev.week_of, "與 " + o.prev.week_of + " 當週相比 " + fmt.signed(step, 2) + "%") }),
        h("p", { class: "stat__sub", text: o ? L("naive median: " + fmt.num(o.r.naive_index, 1) + " · week of " + o.r.week_of,
          "單純中位數：" + fmt.num(o.r.naive_index, 1) + " · " + o.r.week_of + " 當週") : "" })));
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
          customdata: s.map((r) => [r.matched == null ? L("first week", "第一週")
            : L(fmt.num(r.changed) + " of " + fmt.num(r.matched) + " changed", fmt.num(r.matched) + " 筆中 " + fmt.num(r.changed) + " 筆變動")]),
          line: { color: S.PROVIDER_TOKEN[p], width: 2 },
          hovertemplate: NAME[p] + " <b>%{y:.2f}</b> · %{customdata[0]}<extra></extra>",
        };
      });
      return {
        data,
        layout: {
          hovermode: "x unified", margin: { l: 8, r: 16, t: 28, b: 8 },
          xaxis: { type: "date", showgrid: false, hoverformat: WEEK() },
          yaxis: { title: { text: L("index, first week = 100", "指數（第一週 = 100）") }, range: indexRange(data.flatMap((t) => t.y)) },
          shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 100, y1: 100, line: { color: "@ink2", width: 1.5, dash: "dash" } }],
        },
      };
    });
  }

  function drawNaive() {
    S.plot(el.naive, () => {
      const data = [], annotations = [];
      const layout = { hovermode: "x unified", showlegend: false, margin: { l: 8, r: 12, t: 12, b: 8 } };
      P.forEach((p, i) => {
        const s = series(p);
        const ax = i === 0 ? "" : String(i + 1);
        const top = 1 - i / 3, bottom = top - 1 / 3 + 0.07;
        layout["yaxis" + ax] = { domain: [bottom, top - 0.02], anchor: "x" + ax, nticks: 4,
          range: indexRange(s.map((r) => r.index).concat(s.map((r) => r.naive_index))) };
        layout["xaxis" + ax] = { anchor: "y" + ax, type: "date", showticklabels: i === 2, showgrid: false,
          matches: i ? "x" : undefined, hoverformat: WEEK() };
        data.push({ type: "scatter", mode: "lines", name: NAME[p] + L(" chained", " 連鎖"), xaxis: "x" + ax, yaxis: "y" + ax, connectgaps: false,
          x: s.map((r) => r.week_of), y: s.map((r) => r.index), line: { color: S.PROVIDER_TOKEN[p], width: 2 },
          hovertemplate: L("chained", "連鎖") + " %{y:.1f}<extra>" + NAME[p] + "</extra>" });
        data.push({ type: "scatter", mode: "lines", name: NAME[p] + L(" naive median", " 單純中位數"), xaxis: "x" + ax, yaxis: "y" + ax, connectgaps: false,
          x: s.map((r) => r.week_of), y: s.map((r) => r.naive_index), line: { color: "@ink2", width: 1.5 },
          hovertemplate: L("naive", "單純") + " %{y:.1f}<extra>" + NAME[p] + "</extra>" });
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
      ? L("Weeks with any change: " + counts.map((c) => NAME[c.p] + " " + c.moved + " of " + c.weeks).join(" · ") + ".",
        "有任何變動的週數：" + counts.map((c) => NAME[c.p] + " " + c.weeks + " 週中 " + c.moved + " 週").join(" · ") + "。")
      : L("No price was listed in two weeks running.", "沒有連續兩週都有列出的價格。");
    S.plot(el.changed, () => ({
      data: P.map((p) => {
        const s = series(p).filter((r) => r.matched);
        return {
          type: "bar", name: NAME[p], meta: { provider: p }, x: s.map((r) => r.week_of),
          y: s.map((r) => (r.matched ? (r.changed / r.matched) * 100 : null)),
          customdata: s.map((r) => [fmt.num(r.changed), fmt.num(r.matched)]),
          marker: { color: S.PROVIDER_TOKEN[p], cornerradius: 2 },
          hovertemplate: NAME[p] + " <b>%{y:.1f}%</b> · "
            + L("%{customdata[0]} of %{customdata[1]}", "%{customdata[1]} 筆中 %{customdata[0]} 筆") + "<extra></extra>",
        };
      }),
      layout: {
        barmode: "group", bargap: 0.25, bargroupgap: 0.1, hovermode: "x unified",
        margin: { l: 8, r: 12, t: 28, b: 8 },
        xaxis: { type: "date", showgrid: false, hoverformat: WEEK() },
        yaxis: { ticksuffix: "%", rangemode: "tozero", title: { text: L("changed", "變動比例") } },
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
      const chart = h("div", { class: "chart chart--mini", role: "img", "aria-label": L("Cheapest " + c.label + " per GPU-hour by week and cloud",
        "各雲端每週 " + c.label_zh + " 的每 GPU 小時最低價") });
      box.append(title, chart);
      grid.append(box);
      S.plot(chart, () => ({
        data: P.map((p) => {
          const s = D.history.filter((r) => r.class_id === c.id && r.provider === p && r.price_type === st.type)
            .sort((a, b) => (a.week_of < b.week_of ? -1 : 1));
          return {
            // One week is a point, not a line, and would not show without a marker.
            type: "scatter", mode: s.length > 1 ? "lines" : "markers", name: NAME[p], meta: { provider: p }, showlegend: false,
            x: s.map((r) => r.week_of), y: s.map((r) => r.floor), line: { color: S.PROVIDER_TOKEN[p], width: 2 },
            marker: { color: S.PROVIDER_TOKEN[p], size: 8, line: { color: "@panel", width: 2 } },
            hovertemplate: NAME[p] + " <b>$%{y:.2f}</b><extra></extra>",
          };
        }),
        layout: {
          hovermode: "x unified", margin: { l: 4, r: 8, t: 4, b: 4 },
          xaxis: { type: "date", showgrid: false, nticks: 3, hoverformat: WEEK() },
          yaxis: { tickprefix: "$", nticks: 4, rangemode: "tozero" },
        },
      }));
    }
    if (!list.length) el.floors.append(h("p", { class: "empty", text: L("No machine class uses this accelerator.", "沒有機型使用這款加速器。") }));
  }

  /* ---------------------------------------------------------------- timeline */
  function events() {
    return D.timeline.filter((e) => (!st.prov || e.provider === st.prov)
      && (!st.kind || (st.kind === "launch" ? LAUNCH.has(e.kind) : !LAUNCH.has(e.kind))));
  }
  function drawTimeline() {
    const ev = events();
    const launches = ev.filter((e) => LAUNCH.has(e.kind)).length, exits = ev.length - launches;
    const none = L("No events for this selection.", "這個條件下沒有事件。");
    el.tlSub.textContent = ev.length
      ? L(`${ev.length} event${ev.length === 1 ? "" : "s"}: ${launches} launch${launches === 1 ? "" : "es"}, `
          + `${exits} exit${exits === 1 ? "" : "s"}, since ${D.weeks[0]}`,
        `自 ${D.weeks[0]} 起共 ${ev.length} 個事件：上架 ${launches} 個、下架 ${exits} 個`)
      : none;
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
            customdata: rows.map((g) => [g.items.length, L(g.items.length === 1 ? "event" : "events", "個事件"),
              g.items.slice(0, 8).join("<br>") + (g.items.length > 8
                ? "<br>" + L("+" + (g.items.length - 8) + " more", "另有 " + (g.items.length - 8) + " 項") : "")]),
            hovertemplate: NAME[p] + " · %{customdata[0]} " + "%{customdata[1]}<br>%{customdata[2]}<extra></extra>",
            showlegend: false,
          };
        }),
        layout: {
          margin: { l: 8, r: 16, t: 8, b: 8 },
          xaxis: { type: "date", range: [shift(D.weeks[0], -6), shift(D.weeks[D.weeks.length - 1], 6)], hoverformat: WEEK() },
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
    if (!ev.length) el.tlList.append(h("li", { class: "dash", text: none }));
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
      case "model launch": return [a, L(" first listed", " 首次上架")];
      case "model exit": return [a, L(" last listed", " 下架")];
      case "region launch": return [a, L(" starts selling GPUs", " 開始販售 GPU")];
      case "region exit": return [a, L(" last sold GPUs", " 停止販售 GPU")];
      case "model reaches region": return [a, L(" reaches " + b, " 進駐 " + b)];
      case "model leaves region": return [a, L(" last listed in " + b, " 撤出 " + b)];
      default: return [e.subject, " " + L(e.kind, KIND_ZH[e.kind])];
    }
  }

  /* ---------------------------------------------------------------- tables
   * Column labels are read each time a table is filled, so they follow the language. */
  function bindTables() {
    const weekCol = () => ({ key: "week_of", label: L("Week of", "週次") });
    const cloudCol = () => ({ key: "provider", label: L("Cloud", "雲端"), fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) });
    const provCols = (f) => P.map((p) => ({ key: p, label: NAME[p], num: true, fmt: (v) => (v == null ? "—" : f(v)) }));
    const wide = (pick) => D.weeks.map((w) => {
      const row = { week_of: w };
      for (const p of P) { const r = series(p).find((x) => x.week_of === w); row[p] = r ? pick(r) : null; }
      return row;
    });
    S.tableView($("p-index"), () => ({ cols: [weekCol()].concat(provCols((v) => fmt.num(v, 2))), rows: wide((r) => r.index), sort: { key: "week_of", dir: -1 } }));
    S.tableView($("p-naive"), () => ({ cols: [weekCol()].concat(provCols((v) => fmt.num(v, 2))), rows: wide((r) => r.naive_index), sort: { key: "week_of", dir: -1 } }));
    S.tableView($("p-changed"), () => ({ cols: [weekCol()].concat(provCols((v) => v)),
      rows: wide((r) => (r.matched ? fmt.num(r.changed) + " / " + fmt.num(r.matched) : null)), sort: { key: "week_of", dir: -1 } }));
    S.tableView($("p-floors"), () => {
      const list = D.classes.filter((c) => st.model === "all" || c.model === st.model);
      const rows = D.history.filter((r) => r.price_type === st.type && list.some((c) => c.id === r.class_id))
        .map((r) => ({ ...r, label: shortLabel(list.find((c) => c.id === r.class_id)) }));
      return {
        rows, sort: { key: "week_of", dir: -1 },
        cols: [weekCol(), { key: "label", label: L("Class", "機型") }, cloudCol(),
          { key: "floor", label: L("Floor", "最低價"), num: true, fmt: (v) => fmt.usd(v) },
          { key: "median", label: L("Median", "中位數"), num: true, fmt: (v) => fmt.usd(v) },
          { key: "regions", label: L("Regions", "區域數"), num: true }],
      };
    });
    S.tableView($("p-timeline"), () => ({
      rows: events(), sort: { key: "week_of", dir: -1 },
      cols: [weekCol(), cloudCol(),
        { key: "kind", label: L("Event", "事件"), fmt: (v) => L(v, KIND_ZH[v]) }, { key: "subject", label: L("What", "內容") }],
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
      el.kpis.append(h("p", { class: "empty", text: L("The price data did not load (" + e.message + "). Reload to try again.",
        "價格資料載入失敗（" + e.message + "）。請重新整理再試一次。") }));
      return;
    }
    S.setGeo(D.raw.geo_zh);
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
    S.onLang(() => { renderIndex(); renderTimeline(); });
  }
  start();
})();
