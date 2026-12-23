/* GPU prices, region by region (index.html).
 * One filter row (machine class, price type, continent) scopes every pane; clicking a market in
 * the table selects it on the map and in the premium strip. All numbers come from
 * data/gpu.json, written by pricing_tracker/export_data.py. */
(function () {
  "use strict";
  const S = window.Site;
  const { h, fmt, dot } = S;
  const P = S.PROVIDERS;
  const NAME = { AWS: "AWS", Azure: "Azure", GCP: "Google" };
  const TYPE = { ondemand: "on-demand", spot: "spot" };
  const MODEL_ORDER = ["GB300", "GB200", "B300", "B200", "H200", "H100", "MI300X", "A100-80GB",
    "A100", "RTX PRO 6000", "L40S", "L4", "A10G", "A10", "T4", "V100"];
  const US_ORDER = { "US East": 0, "US Central": 1, "US West": 2 };
  const JITTER = { AWS: [0.9, -1.6], Azure: [-0.9, 0], GCP: [0.9, 1.6] };
  const VIEW = {
    "North America": { lon: [-128, -62], lat: [12, 58] },
    "South America": { lon: [-86, -32], lat: [-46, 12] },
    Europe: { lon: [-12, 34], lat: [35, 66] },
    "Middle East": { lon: [30, 60], lat: [12, 42] },
    Africa: { lon: [-20, 52], lat: [-36, 38] },
    Asia: { lon: [66, 148], lat: [-12, 50] },
    Oceania: { lon: [108, 180], lat: [-48, -6] },
  };

  const $ = (id) => document.getElementById(id);
  const el = {
    cls: $("f-class"), type: $("f-type"), cont: $("f-cont"), kpis: $("kpis"),
    marketTable: $("market-table"), marketSub: $("market-sub"),
    map: $("c-map"), premium: $("c-premium"), premiumSub: $("premium-sub"),
    classes: $("c-classes"), spot: $("c-spot"), spotSub: $("spot-sub"), catalog: $("c-catalog"),
  };
  const st = { cls: null, type: "ondemand", cont: "", market: null };
  let D = null;

  /* ---------------------------------------------------------------- data */
  function prepare(raw) {
    const regions = new Map();
    for (const r of S.objects(raw.regions)) regions.set(r.provider + "|" + r.region, r);
    const geo = (p, r) => regions.get(p + "|" + r) || {};
    const withGeo = (rows) => rows.map((r) => ({ ...geo(r.provider, r.region), ...r }));
    const classes = raw.classes;
    return {
      raw, regions, classes,
      cls: new Map(classes.map((c) => [c.id, c])),
      prices: withGeo(S.objects(raw.class_prices)),
      models: withGeo(S.objects(raw.model_region)),
      spot: withGeo(S.objects(raw.spot)),
      continents: Array.from(new Set(S.objects(raw.regions).map((r) => r.continent))).filter(Boolean).sort(),
    };
  }
  const inCont = (r) => !st.cont || r.continent === st.cont;
  /* "8x A100 80GB node" -> "8x A100 80GB": the words before the first lower-case one. */
  const shortLabel = (c) => {
    const out = [];
    for (const w of c.label.split(" ")) { if (/^[a-z]+$/.test(w)) break; out.push(w); }
    return out.join(" ");
  };
  const place = (r) => [r.city, r.country].filter(Boolean).join(", ") || r.region;

  function current() {
    return D.prices.filter((r) => r.class_id === st.cls && r.price_type === st.type && inCont(r));
  }
  function floors(rows) {
    const out = {};
    for (const r of rows) if (!out[r.provider] || r.price_per_gpu < out[r.provider].price_per_gpu) out[r.provider] = r;
    return out;
  }
  function withPremium(rows) {
    const f = floors(D.prices.filter((r) => r.class_id === st.cls && r.price_type === st.type));
    return rows.map((r) => ({ ...r, premium: f[r.provider] ? r.price_per_gpu / f[r.provider].price_per_gpu - 1 : null }));
  }
  function markets(rows) {
    const by = new Map();
    for (const r of rows) {
      if (!r.market) continue;
      if (!by.has(r.market)) by.set(r.market, { market: r.market, continent: r.continent, best: {} , n: {} });
      const m = by.get(r.market);
      m.n[r.provider] = (m.n[r.provider] || 0) + 1;
      if (!m.best[r.provider] || r.price_per_gpu < m.best[r.provider].price_per_gpu) m.best[r.provider] = r;
    }
    return Array.from(by.values()).map((m) => {
      const prices = P.map((p) => m.best[p] && m.best[p].price_per_gpu).filter((v) => v != null);
      const lo = Math.min(...prices), hi = Math.max(...prices);
      const cheapest = P.find((p) => m.best[p] && m.best[p].price_per_gpu === lo);
      return { ...m, lo, providers: prices.length, cheapest,
        spread: prices.length > 1 ? hi / lo - 1 : null,
        AWS: m.best.AWS ? m.best.AWS.price_per_gpu : null,
        Azure: m.best.Azure ? m.best.Azure.price_per_gpu : null,
        GCP: m.best.GCP ? m.best.GCP.price_per_gpu : null };
    });
  }
  function median(xs) {
    const s = xs.filter((x) => x != null && !Number.isNaN(x)).sort((a, b) => a - b);
    if (!s.length) return null;
    const m = Math.floor(s.length / 2);
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  }
  function machine(p) {
    const c = D.cls.get(st.cls);
    const m = c && c.machines[p];
    if (!m) return null;
    const parts = [m.name, m.gpus === 1 ? "1 GPU" : m.gpus + " GPUs"];
    if (m.vcpus) parts.push(m.vcpus + " vCPU");
    if (m.ram_gib) parts.push(m.ram_gib + " GiB");
    return parts.join(" · ");
  }

  /* ---------------------------------------------------------------- figures (stat tiles) */
  function renderKpis(rows) {
    el.kpis.textContent = "";
    const c = D.cls.get(st.cls);
    const f = floors(rows);
    const all = Object.values(f);
    const best = all.length ? all.reduce((a, b) => (a.price_per_gpu <= b.price_per_gpu ? a : b)) : null;
    const scope = st.cont ? " in " + st.cont : "";
    el.kpis.append(h("div", { class: "stat" },
      h("p", { class: "stat__label", text: "Cheapest " + shortLabel(c) + ", " + TYPE[st.type] + scope }),
      h("p", { class: "stat__value stat__value--hero" }, best ? fmt.usd(best.price_per_gpu) : "—",
        h("span", { class: "stat__unit", text: " /GPU-hr" })),
      h("p", { class: "stat__sub", text: best ? NAME[best.provider] + " · " + best.region + " · " + place(best) : "Not sold here at this price type" })));
    for (const p of P) {
      const r = f[p];
      const n = rows.filter((x) => x.provider === p).length;
      el.kpis.append(h("div", { class: "stat" },
        h("p", { class: "stat__label" }, dot(p), NAME[p] + " floor"),
        h("p", { class: "stat__value" }, r ? fmt.usd(r.price_per_gpu) : "—"),
        h("p", { class: "stat__sub", text: r ? r.region + " · " + n + " region" + (n === 1 ? "" : "s") + " sell it" : "Not sold" + scope + " at " + TYPE[st.type] }),
        h("p", { class: "stat__sub", text: machine(p) || "No equivalent machine" })));
    }
  }

  /* ---------------------------------------------------------------- market table */
  function priceCell(p) {
    return (v, row) => {
      const r = row.best[p];
      if (!r) return h("span", { class: "dash", text: "—" });
      return h("span", {}, fmt.usd(r.price_per_gpu),
        row.cheapest === p && row.providers > 1 ? h("span", { class: "tag", text: "LOW" }) : null,
        h("span", { class: "sub", text: r.region + (row.n[p] > 1 ? " +" + (row.n[p] - 1) : "") }));
    };
  }
  function renderMarkets(rows) {
    const ms = markets(rows);
    const shared = ms.filter((m) => m.providers === 3);
    const gap = median(shared.map((m) => m.spread));
    el.marketSub.textContent = ms.length
      ? `${ms.length} markets · all three sell it in ${shared.length}` + (gap != null ? ` · median gap between cheapest and dearest there: ${fmt.pct(gap)}` : "")
      : "No market sells this machine at this price type.";
    if (st.market && !ms.some((m) => m.market === st.market)) st.market = null;
    S.table(el.marketTable, {
      caption: "Cheapest region per provider in each market",
      rows: ms,
      sort: { key: "lo", dir: 1 },
      empty: "Nothing sold here: try another continent or price type.",
      rowAttrs: (m) => ({
        class: "is-clickable", tabindex: "0", "aria-selected": String(m.market === st.market),
        onclick: () => selectMarket(m.market),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectMarket(m.market); } },
      }),
      cols: [
        { key: "market", label: "Market", sort: (m) => (m.market in US_ORDER ? "US " + US_ORDER[m.market] : m.market),
          fmt: (v, m) => h("span", {}, v, h("span", { class: "sub", text: m.continent || "" })) },
        ...P.map((p) => ({ key: p, num: true, head: h("span", { class: "th-prov" }, dot(p), NAME[p]),
          label: NAME[p], fmt: priceCell(p), cls: (m) => (m.cheapest === p && m.providers > 1 ? "is-low" : "") })),
        { key: "spread", label: "Gap", num: true, fmt: (v) => (v == null ? h("span", { class: "dash", text: "—" }) : "+" + fmt.pct(v)) },
      ],
    });
  }
  function selectMarket(m) {
    st.market = st.market === m ? null : m;
    S.state.set({ market: st.market });
    for (const tr of el.marketTable.querySelectorAll("tbody tr")) {
      const name = tr.firstChild && tr.firstChild.firstChild ? tr.firstChild.firstChild.textContent : "";
      tr.setAttribute("aria-selected", String(name === st.market));
    }
    drawMap();
    drawPremium();
  }

  /* ---------------------------------------------------------------- map */
  function drawMap() {
    S.plot(el.map, () => {
      const rows = withPremium(current()).filter((r) => r.lat != null);
      const data = P.map((p) => {
        const rs = rows.filter((r) => r.provider === p);
        const sel = (r) => st.market && r.market === st.market;
        return {
          type: "scattergeo", mode: "markers", name: NAME[p], meta: { provider: p },
          lat: rs.map((r) => r.lat + JITTER[p][0]), lon: rs.map((r) => r.lon + JITTER[p][1]),
          customdata: rs.map((r) => [fmt.usd(r.price_per_gpu), r.region, place(r), r.premium ? "+" + fmt.pct(r.premium) + " vs " + NAME[p] + "'s cheapest region" : NAME[p] + "'s cheapest region"]),
          hovertemplate: "<b>%{customdata[0]}</b> per GPU-hour<br>" + NAME[p] + " · %{customdata[1]}<br>%{customdata[2]}<br>%{customdata[3]}<extra></extra>",
          marker: {
            color: S.PROVIDER_TOKEN[p], size: rs.map((r) => (sel(r) ? 15 : 10)),
            opacity: rs.map((r) => (st.market && !sel(r) ? 0.35 : 1)),
            line: { color: "@panel", width: 2 },
          },
        };
      });
      const v = VIEW[st.cont];
      return {
        data,
        layout: {
          margin: { l: 0, r: 0, t: 0, b: 0 },
          legend: { y: 0.02, yanchor: "bottom", x: 0.01 },
          geo: {
            projection: { type: "natural earth" }, showframe: false, bgcolor: "rgba(0,0,0,0)",
            showland: true, landcolor: "@raised", showocean: true, oceancolor: "@panel",
            showcountries: true, countrycolor: "@rule", countrywidth: 0.5,
            showcoastlines: true, coastlinecolor: "@axis", coastlinewidth: 0.5, showlakes: false,
            lataxis: { range: v ? v.lat : [-50, 72] }, lonaxis: { range: v ? v.lon : [-170, 180] },
          },
        },
      };
    });
  }

  /* ---------------------------------------------------------------- regional premium */
  function drawPremium() {
    const rows = withPremium(current());
    const med = P.map((p) => [p, median(rows.filter((r) => r.provider === p).map((r) => r.premium))]);
    el.premiumSub.textContent = "Median region costs " + med.filter(([, m]) => m != null)
      .map(([p, m]) => NAME[p] + " +" + fmt.pct(m)).join(" · ") + " over that cloud's cheapest region";
    S.plot(el.premium, () => {
      const data = P.map((p, i) => {
        const rs = rows.filter((r) => r.provider === p).sort((a, b) => a.premium - b.premium);
        const sel = (r) => st.market && r.market === st.market;
        return {
          type: "scatter", mode: "markers", name: NAME[p], meta: { provider: p }, showlegend: false,
          x: rs.map((r) => r.premium * 100),
          y: rs.map((r, k) => i + ((k % 5) - 2) * 0.09),
          customdata: rs.map((r) => [fmt.usd(r.price_per_gpu), r.region, place(r)]),
          hovertemplate: "<b>+%{x:.0f}%</b> · %{customdata[0]} per GPU-hour<br>" + NAME[p] + " · %{customdata[1]}<br>%{customdata[2]}<extra></extra>",
          marker: { color: S.PROVIDER_TOKEN[p], size: rs.map((r) => (sel(r) ? 14 : 9)),
            opacity: rs.map((r) => (st.market && !sel(r) ? 0.35 : 1)), line: { color: "@panel", width: 2 } },
        };
      });
      return {
        data,
        layout: {
          margin: { l: 8, r: 16, t: 8, b: 8 },
          xaxis: { title: { text: "above that cloud's cheapest full region" }, ticksuffix: "%", zeroline: true,
            range: [-6, Math.max(20, ...rows.map((r) => (r.premium || 0) * 100)) * 1.06] },
          yaxis: { tickvals: [0, 1, 2], ticktext: P.map((p) => NAME[p]), range: [-0.6, 2.6], showgrid: false, tickfont: { family: S.tok("font-sans"), size: 12 } },
          hovermode: "closest",
        },
      };
    });
  }

  /* ---------------------------------------------------------------- like for like, every class */
  function classFloors() {
    const out = [];
    for (const c of D.classes) {
      const rows = D.prices.filter((r) => r.class_id === c.id && r.price_type === st.type && inCont(r));
      const f = floors(rows);
      out.push({ c, f });
    }
    return out;
  }
  function drawClasses() {
    S.plot(el.classes, () => {
      const fl = classFloors();
      // Two lines from the third word on ("8x A100<br>80GB"), so nine labels fit level.
      const x = fl.map((o) => {
        const w = shortLabel(o.c).split(" ");
        return w.length > 2 ? w.slice(0, 2).join(" ") + "<br>" + w.slice(2).join(" ") : w.join(" ");
      });
      const data = P.map((p) => ({
        type: "bar", name: NAME[p], meta: { provider: p }, x,
        y: fl.map((o) => (o.f[p] ? o.f[p].price_per_gpu : null)),
        customdata: fl.map((o) => (o.f[p] ? [o.c.machines[p] ? o.c.machines[p].name : "", o.f[p].region] : ["", ""])),
        hovertemplate: "<b>$%{y:.2f}</b> per GPU-hour<br>" + NAME[p] + " %{customdata[0]} in %{customdata[1]}<extra></extra>",
        marker: { color: S.PROVIDER_TOKEN[p], cornerradius: 4,
          opacity: fl.map((o) => (o.c.id === st.cls ? 1 : 0.45)) },
      }));
      return {
        data,
        layout: {
          barmode: "group", bargap: 0.3, bargroupgap: 0.12,
          margin: { l: 8, r: 8, t: 28, b: 8 },
          yaxis: { title: { text: "per GPU-hour" }, tickprefix: "$", rangemode: "tozero" },
          xaxis: { showgrid: false, tickangle: 0, tickfont: { family: S.tok("font-mono"), size: 11 } },
          hovermode: "x unified",
        },
      };
    });
  }

  /* ---------------------------------------------------------------- spot discount */
  function spotRows() {
    const c = D.cls.get(st.cls);
    return D.spot.filter((r) => r.gpu_model === c.model && inCont(r));
  }
  function drawSpot() {
    const rows = spotRows();
    const c = D.cls.get(st.cls);
    const med = P.map((p) => [p, median(rows.filter((r) => r.provider === p).map((r) => r.discount)), rows.filter((r) => r.provider === p).length]);
    el.spotSub.textContent = rows.length
      ? "Median " + c.model + " spot discount: " + med.filter(([, m]) => m != null).map(([p, m]) => NAME[p] + " " + fmt.pct(m)).join(" · ")
      : "No " + c.model + " spot prices" + (st.cont ? " in " + st.cont : "") + ".";
    S.plot(el.spot, () => ({
      data: P.map((p) => {
        const rs = rows.filter((r) => r.provider === p);
        return {
          type: "box", name: NAME[p], meta: { provider: p }, orientation: "h", showlegend: false,
          x: rs.map((r) => r.discount * 100), y: rs.map(() => NAME[p]),
          boxpoints: "all", jitter: 0.6, pointpos: 0,
          marker: { color: S.PROVIDER_TOKEN[p], size: 5, opacity: 0.55 },
          line: { color: S.PROVIDER_TOKEN[p], width: 2 }, fillcolor: "rgba(0,0,0,0)",
          customdata: rs.map((r) => [r.region, r.sku, fmt.usd(r.price_usd_hour_od), fmt.usd(r.price_usd_hour_sp)]),
          hovertemplate: "<b>%{x:.0f}% off</b><br>" + NAME[p] + " %{customdata[1]}<br>%{customdata[0]}: %{customdata[3]}/hr spot vs %{customdata[2]}/hr<extra></extra>",
          hoveron: "points",
        };
      }),
      layout: {
        margin: { l: 8, r: 16, t: 8, b: 8 },
        xaxis: { title: { text: "spot discount vs the same machine on demand (%)" }, ticksuffix: "%", range: [0, 100] },
        yaxis: { showgrid: false, categoryorder: "array", categoryarray: P.map((p) => NAME[p]).reverse(), tickfont: { family: S.tok("font-sans"), size: 12 } },
      },
    }));
  }

  /* ---------------------------------------------------------------- every accelerator */
  function catalog() {
    const rows = D.models.filter((r) => r.price_type === st.type && inCont(r));
    const models = MODEL_ORDER.filter((m) => rows.some((r) => r.gpu_model === m));
    const best = {};
    for (const r of rows) {
      const k = r.gpu_model + "|" + r.provider;
      if (!best[k] || r.price_usd_per_gpu_hour < best[k].price_usd_per_gpu_hour) best[k] = r;
    }
    return { models, best };
  }
  function drawCatalog() {
    S.plot(el.catalog, () => {
      const { models, best } = catalog();
      return {
        data: P.map((p) => ({
          type: "bar", name: NAME[p], meta: { provider: p }, x: models,
          y: models.map((m) => (best[m + "|" + p] ? best[m + "|" + p].price_usd_per_gpu_hour : null)),
          customdata: models.map((m) => (best[m + "|" + p] ? [best[m + "|" + p].sku, best[m + "|" + p].region] : ["", ""])),
          hovertemplate: "<b>$%{y:.2f}</b> per GPU-hour<br>" + NAME[p] + " %{customdata[0]}<br>%{customdata[1]}<extra></extra>",
          marker: { color: S.PROVIDER_TOKEN[p], cornerradius: 4 },
        })),
        layout: {
          barmode: "group", bargap: 0.3, bargroupgap: 0.12,
          margin: { l: 8, r: 8, t: 28, b: 8 },
          yaxis: { title: { text: "per GPU-hour" }, tickprefix: "$", rangemode: "tozero" },
          xaxis: { showgrid: false },
          hovermode: "x unified",
        },
      };
    });
  }

  /* ---------------------------------------------------------------- table views */
  function bindTables() {
    const regionCols = [
      { key: "provider", label: "Provider", fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
      { key: "region", label: "Region" },
      { key: "place", label: "Location" },
      { key: "price_per_gpu", label: "Per GPU-hour", num: true, fmt: (v) => fmt.usd(v) },
      { key: "premium", label: "Premium", num: true, fmt: (v) => (v == null ? "—" : "+" + fmt.pct(v)) },
    ];
    const regionRows = () => withPremium(current()).map((r) => ({ ...r, place: place(r) }));
    S.tableView($("p-map"), () => ({ cols: regionCols, rows: regionRows(), sort: { key: "price_per_gpu", dir: 1 } }));
    S.tableView($("p-premium"), () => ({ cols: regionCols, rows: regionRows(), sort: { key: "premium", dir: 1 } }));
    S.tableView($("p-classes"), () => ({
      rows: classFloors().map((o) => ({ label: o.c.label, ...Object.fromEntries(P.map((p) => [p, o.f[p] || null])) })),
      cols: [{ key: "label", label: "Machine class" }].concat(P.map((p) => ({
        key: p, label: NAME[p], num: true, sort: (r) => (r[p] ? r[p].price_per_gpu : null),
        fmt: (v) => (v ? h("span", {}, fmt.usd(v.price_per_gpu), h("span", { class: "sub", text: v.region })) : "—"),
      }))),
    }));
    S.tableView($("p-spot"), () => ({
      rows: spotRows(),
      sort: { key: "discount", dir: -1 },
      cols: [
        { key: "provider", label: "Provider", fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
        { key: "region", label: "Region" }, { key: "sku", label: "SKU" },
        { key: "price_usd_hour_od", label: "On demand /hr", num: true, fmt: (v) => fmt.usd(v) },
        { key: "price_usd_hour_sp", label: "Spot /hr", num: true, fmt: (v) => fmt.usd(v) },
        { key: "discount", label: "Discount", num: true, fmt: (v) => fmt.pct(v) },
      ],
    }));
    S.tableView($("p-catalog"), () => {
      const { models, best } = catalog();
      return {
        rows: models.map((m) => ({ model: m, ...Object.fromEntries(P.map((p) => [p, best[m + "|" + p] || null])) })),
        cols: [{ key: "model", label: "Accelerator" }].concat(P.map((p) => ({
          key: p, label: NAME[p], num: true, sort: (r) => (r[p] ? r[p].price_usd_per_gpu_hour : null),
          fmt: (v) => (v ? h("span", {}, fmt.usd(v.price_usd_per_gpu_hour), h("span", { class: "sub", text: v.sku + " · " + v.region })) : "—"),
        }))),
      };
    });
  }

  /* ---------------------------------------------------------------- wiring */
  function render() {
    const rows = current();
    renderKpis(rows);
    renderMarkets(rows);
    drawMap();
    drawPremium();
    drawClasses();
    drawSpot();
    drawCatalog();
    S.refreshTables();
    S.state.set({ class: st.cls, type: st.type === "ondemand" ? null : st.type, cont: st.cont || null, market: st.market });
  }

  async function start() {
    try {
      D = prepare(await S.load("gpu"));
    } catch (e) {
      el.kpis.textContent = "";
      el.kpis.append(h("p", { class: "empty", text: "The price data did not load (" + e.message + "). Reload to try again." }));
      return;
    }
    if (!el.cls.options.length) for (const c of D.classes) el.cls.append(h("option", { value: c.id, text: c.label }));
    if (el.cont.options.length < 2) for (const c of D.continents) el.cont.append(h("option", { value: c, text: c }));
    st.cls = D.cls.has(S.state.get("class")) ? S.state.get("class") : D.classes[0].id;
    st.type = S.state.get("type") === "spot" ? "spot" : "ondemand";
    st.cont = D.continents.includes(S.state.get("cont")) ? S.state.get("cont") : "";
    st.market = S.state.get("market") || null;
    el.cls.value = st.cls;
    el.cont.value = st.cont;
    S.segSet(el.type, st.type);
    el.cls.addEventListener("change", () => { st.cls = el.cls.value; render(); });
    el.cont.addEventListener("change", () => { st.cont = el.cont.value; st.market = null; render(); });
    S.seg(el.type, (v) => { st.type = v; render(); });
    bindTables();
    render();
  }
  start();
})();
