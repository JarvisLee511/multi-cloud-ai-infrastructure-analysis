/* GPU prices, region by region (index.html).
 * One filter row (machine class, price type, continent) scopes every pane; clicking a market in
 * the table selects it on the map and in the premium strip. All numbers come from
 * data/gpu.json, written by pricing_tracker/export_data.py. */
(function () {
  "use strict";
  const S = window.Site;
  const { h, fmt, dot, L, geo } = S;
  const P = S.PROVIDERS;
  const NAME = { AWS: "AWS", Azure: "Azure", GCP: "Google" };
  const typeName = (t) => (t === "spot" ? L("spot", "Spot") : L("on-demand", "隨需"));
  const PER_HOUR = () => L(" per GPU-hour", " 每 GPU 小時");
  const MODEL_ORDER = ["GB300", "GB200", "B300", "B200", "H200", "H100", "MI300X", "A100-80GB",
    "A100", "RTX PRO 6000", "RTX PRO 4500", "L40S", "L4", "A10G", "A10", "T4", "V100"];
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
    const info = (p, r) => regions.get(p + "|" + r) || {};
    const withGeo = (rows) => rows.map((r) => ({ ...info(r.provider, r.region), ...r }));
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
  const place = S.place;
  const classLabel = (c) => L(c.label, c.label_zh);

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
    const parts = [m.name, L(m.gpus === 1 ? "1 GPU" : m.gpus + " GPUs", m.gpus + " 張 GPU")];
    if (m.vcpus) parts.push(m.vcpus + " vCPU");
    if (m.ram_gib) parts.push(m.ram_gib + " GiB");
    return parts.join(" · ");
  }

  /* Why a cloud that has the machine shows no on-demand price: Google starts some of its machines
   * only at Spot, through its queue (DWS) or against a reservation (`sold` in classes.py). */
  function notOnDemand(p) {
    const m = D.cls.get(st.cls).machines[p];
    if (st.type !== "ondemand" || !m || m.sold.includes("ondemand")) return null;
    if (!m.sold.includes("reserved")) return L("No on-demand sale: Spot or queued (DWS) only", "沒有隨需販售：只能用 Spot 或排隊取得（DWS）");
    const r = floors(D.prices.filter((x) => x.class_id === st.cls && x.price_type === "reserved" && inCont(x)))[p];
    return L("No on-demand sale: Spot, queued (DWS) or reserved" + (r ? " at " + fmt.usd(r.price_per_gpu) : "") + " only",
      "沒有隨需販售：只能用 Spot、排隊取得（DWS）或預留" + (r ? "（預留價 " + fmt.usd(r.price_per_gpu) + "）" : ""));
  }

  /* ---------------------------------------------------------------- figures (stat tiles) */
  function renderKpis(rows) {
    el.kpis.textContent = "";
    const c = D.cls.get(st.cls);
    const f = floors(rows);
    const all = Object.values(f);
    const best = all.length ? all.reduce((a, b) => (a.price_per_gpu <= b.price_per_gpu ? a : b)) : null;
    const type = typeName(st.type);
    el.kpis.append(h("div", { class: "stat" },
      h("p", { class: "stat__label", text: L("Cheapest " + shortLabel(c) + ", " + type + (st.cont ? " in " + st.cont : ""),
        shortLabel(c) + " 最低價，" + type + (st.cont ? "(" + geo(st.cont) + ")" : "")) }),
      h("p", { class: "stat__value stat__value--hero" }, best ? fmt.usd(best.price_per_gpu) : "—",
        h("span", { class: "stat__unit", text: L(" /GPU-hr", " /GPU 小時") })),
      h("p", { class: "stat__sub", text: best ? NAME[best.provider] + " · " + best.region + " · " + place(best)
        : L("Not sold here at this price type", "這個價格類型在此沒有販售") })));
    for (const p of P) {
      const r = f[p];
      const n = rows.filter((x) => x.provider === p).length;
      el.kpis.append(h("div", { class: "stat" },
        h("p", { class: "stat__label" }, dot(p), NAME[p] + L(" floor", " 最低價")),
        h("p", { class: "stat__value" }, r ? fmt.usd(r.price_per_gpu) : "—"),
        h("p", { class: "stat__sub", text: r
          ? r.region + " · " + L(n + " region" + (n === 1 ? "" : "s"), n + " 個區域")
          : notOnDemand(p) || L("Not sold" + (st.cont ? " in " + st.cont : "") + " at " + type, (st.cont ? geo(st.cont) : "") + "沒有以" + type + "販售") }),
        h("p", { class: "stat__sub", text: machine(p) || L("No equivalent machine", "沒有對應的機型") })));
    }
  }

  /* ---------------------------------------------------------------- market table */
  function priceCell(p) {
    return (v, row) => {
      const r = row.best[p];
      if (!r) return h("span", { class: "dash", text: "—" });
      return h("span", {}, fmt.usd(r.price_per_gpu),
        row.cheapest === p && row.providers > 1 ? h("span", { class: "tag", text: L("LOW", "最低") }) : null,
        h("span", { class: "sub", text: r.region + (row.n[p] > 1 ? " +" + (row.n[p] - 1) : "") }));
    };
  }
  function renderMarkets(rows) {
    const ms = markets(rows);
    const shared = ms.filter((m) => m.providers === 3);
    const gap = median(shared.map((m) => m.spread));
    el.marketSub.textContent = ms.length
      ? L(`${ms.length} markets · all three sell it in ${shared.length}` + (gap != null ? ` · median gap between cheapest and dearest there: ${fmt.pct(gap)}` : ""),
        `${ms.length} 個市場 · 三家都有販售的有 ${shared.length} 個` + (gap != null ? ` · 這些市場裡最便宜與最貴的價差中位數：${fmt.pct(gap)}` : ""))
      : L("No market sells this machine at this price type.", "沒有任何市場以這個價格類型販售這款機器。");
    if (st.market && !ms.some((m) => m.market === st.market)) st.market = null;
    S.table(el.marketTable, {
      caption: L("Cheapest region per provider in each market", "各市場中各供應商最便宜的區域"),
      rows: ms,
      sort: { key: "lo", dir: 1 },
      empty: L("Nothing sold here: try another continent or price type.", "這裡沒有販售：試試其他洲別或價格類型。"),
      rowAttrs: (m) => ({
        class: "is-clickable", tabindex: "0", "data-market": m.market, "aria-selected": String(m.market === st.market),
        onclick: () => selectMarket(m.market),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectMarket(m.market); } },
      }),
      cols: [
        { key: "market", label: L("Market", "市場"), sort: (m) => (m.market in US_ORDER ? "US " + US_ORDER[m.market] : m.market),
          fmt: (v, m) => h("span", {}, geo(v), h("span", { class: "sub", text: geo(m.continent) || "" })) },
        ...P.map((p) => ({ key: p, num: true, head: h("span", { class: "th-prov" }, dot(p), NAME[p]),
          label: NAME[p], fmt: priceCell(p), cls: (m) => (m.cheapest === p && m.providers > 1 ? "is-low" : "") })),
        { key: "spread", label: L("Gap", "價差"), num: true, fmt: (v) => (v == null ? h("span", { class: "dash", text: "—" }) : "+" + fmt.pct(v)) },
      ],
    });
  }
  function selectMarket(m) {
    st.market = st.market === m ? null : m;
    S.state.set({ market: st.market });
    for (const tr of el.marketTable.querySelectorAll("tbody tr")) {
      tr.setAttribute("aria-selected", String(tr.dataset.market === st.market));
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
          customdata: rs.map((r) => [fmt.usd(r.price_per_gpu), r.region, place(r), r.premium
            ? L("+" + fmt.pct(r.premium) + " vs " + NAME[p] + "'s cheapest region", "比 " + NAME[p] + " 最便宜的區域高 " + fmt.pct(r.premium))
            : L(NAME[p] + "'s cheapest region", NAME[p] + " 最便宜的區域")]),
          hovertemplate: "<b>%{customdata[0]}</b>" + PER_HOUR() + "<br>" + NAME[p] + " · %{customdata[1]}<br>%{customdata[2]}<br>%{customdata[3]}<extra></extra>",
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
    const list = med.filter(([, m]) => m != null).map(([p, m]) => NAME[p] + " +" + fmt.pct(m)).join(" · ");
    el.premiumSub.textContent = L("Median region costs " + list + " over that cloud's cheapest region",
      "區域價格的中位數比該雲端最便宜的區域高：" + list);
    S.plot(el.premium, () => {
      const data = P.map((p, i) => {
        const rs = rows.filter((r) => r.provider === p).sort((a, b) => a.premium - b.premium);
        const sel = (r) => st.market && r.market === st.market;
        return {
          type: "scatter", mode: "markers", name: NAME[p], meta: { provider: p }, showlegend: false,
          x: rs.map((r) => r.premium * 100),
          y: rs.map((r, k) => i + ((k % 5) - 2) * 0.09),
          customdata: rs.map((r) => [fmt.usd(r.price_per_gpu), r.region, place(r)]),
          hovertemplate: "<b>+%{x:.0f}%</b> · %{customdata[0]}" + PER_HOUR() + "<br>" + NAME[p] + " · %{customdata[1]}<br>%{customdata[2]}<extra></extra>",
          marker: { color: S.PROVIDER_TOKEN[p], size: rs.map((r) => (sel(r) ? 14 : 9)),
            opacity: rs.map((r) => (st.market && !sel(r) ? 0.35 : 1)), line: { color: "@panel", width: 2 } },
        };
      });
      return {
        data,
        layout: {
          margin: { l: 8, r: 16, t: 8, b: 8 },
          xaxis: { title: { text: L("above that cloud's cheapest full region", "高於該雲端最便宜正式區域的幅度") }, ticksuffix: "%", zeroline: true,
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
  /* Nine names on one level axis need about 60px each. In a narrower pane the chart lies on its
   * side, where every name has a line to itself. The width reads 0 while the table view is open. */
  let sideways = false;
  const wantsSideways = () => (el.classes.clientWidth ? el.classes.clientWidth < 600 : sideways);
  function drawClasses() {
    S.plot(el.classes, () => {
      sideways = wantsSideways();
      el.classes.classList.toggle("chart--phone-tall", sideways);
      const fl = classFloors();
      // Two lines from the third word on ("8x A100<br>80GB"), so nine labels fit level.
      const names = fl.map((o) => {
        const w = shortLabel(o.c).split(" ");
        return w.length > 2 && !sideways ? w.slice(0, 2).join(" ") + "<br>" + w.slice(2).join(" ") : w.join(" ");
      });
      const data = P.map((p) => {
        const price = fl.map((o) => (o.f[p] ? o.f[p].price_per_gpu : null));
        return {
          type: "bar", name: NAME[p], meta: { provider: p }, orientation: sideways ? "h" : "v",
          x: sideways ? price : names, y: sideways ? names : price,
          customdata: fl.map((o) => (o.f[p] ? [o.c.machines[p] ? o.c.machines[p].name : "", o.f[p].region] : ["", ""])),
          hovertemplate: "<b>$%{" + (sideways ? "x" : "y") + ":.2f}</b>" + PER_HOUR() + "<br>" + NAME[p] + L(" %{customdata[0]} in %{customdata[1]}", " %{customdata[0]}，位於 %{customdata[1]}") + "<extra></extra>",
          marker: { color: S.PROVIDER_TOKEN[p], cornerradius: 4,
            opacity: fl.map((o) => (o.c.id === st.cls ? 1 : 0.45)) },
        };
      });
      const prices = { title: { text: L("per GPU-hour", "每 GPU 小時") }, tickprefix: "$", rangemode: "tozero" };
      const classes = { showgrid: false, tickangle: 0, tickfont: { family: S.tok("font-mono"), size: 11 } };
      return {
        data,
        layout: {
          barmode: "group", bargap: 0.3, bargroupgap: 0.12,
          margin: { l: 8, r: 8, t: 28, b: 8 },
          xaxis: sideways ? prices : classes,
          yaxis: sideways ? { ...classes, autorange: "reversed" } : prices,
          hovermode: sideways ? "y unified" : "x unified",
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
    const list = med.filter(([, m]) => m != null).map(([p, m]) => NAME[p] + " " + fmt.pct(m)).join(" · ");
    el.spotSub.textContent = rows.length
      ? L("Median " + c.model + " spot discount: " + list, c.model + " Spot 折扣的中位數：" + list)
      : L("No " + c.model + " spot prices" + (st.cont ? " in " + st.cont : "") + ".",
        (st.cont ? geo(st.cont) : "") + "沒有 " + c.model + " 的 Spot 價格。");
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
          hovertemplate: L("<b>%{x:.0f}% off</b>", "<b>便宜 %{x:.0f}%</b>") + "<br>" + NAME[p] + " %{customdata[1]}<br>"
            + L("%{customdata[0]}: %{customdata[3]}/hr spot vs %{customdata[2]}/hr", "%{customdata[0]}：Spot 每小時 %{customdata[3]}，隨需 %{customdata[2]}") + "<extra></extra>",
          hoveron: "points",
        };
      }),
      layout: {
        margin: { l: 8, r: 16, t: 8, b: 8 },
        xaxis: { title: { text: L("spot discount on the same machine", "Spot 相對同一機器隨需價格的折扣（%）") }, ticksuffix: "%", range: [0, 100] },
        yaxis: { showgrid: false, categoryorder: "array", categoryarray: P.map((p) => NAME[p]).reverse(), tickfont: { family: S.tok("font-sans"), size: 12 } },
      },
    }));
  }

  /* ---------------------------------------------------------------- GPU by GPU */
  /* The chart keeps to MODEL_ORDER; the table lists every accelerator with a price. */
  function catalog(all) {
    const rows = D.models.filter((r) => r.price_type === st.type && inCont(r));
    const others = all ? [...new Set(rows.map((r) => r.gpu_model))].filter((m) => !MODEL_ORDER.includes(m)).sort() : [];
    const models = MODEL_ORDER.filter((m) => rows.some((r) => r.gpu_model === m)).concat(others);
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
          hovertemplate: "<b>$%{y:.2f}</b>" + PER_HOUR() + "<br>" + NAME[p] + " %{customdata[0]}<br>%{customdata[1]}<extra></extra>",
          marker: { color: S.PROVIDER_TOKEN[p], cornerradius: 4 },
        })),
        layout: {
          barmode: "group", bargap: 0.3, bargroupgap: 0.12,
          margin: { l: 8, r: 8, t: 28, b: 8 },
          yaxis: { title: { text: L("per GPU-hour", "每 GPU 小時") }, tickprefix: "$", rangemode: "tozero" },
          xaxis: { showgrid: false },
          hovermode: "x unified",
        },
      };
    });
  }

  /* ---------------------------------------------------------------- table views */
  function bindTables() {
    /* Column labels are read each time a table is filled, so they follow the language. */
    const provider = () => ({ key: "provider", label: L("Provider", "供應商"), fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) });
    const regionCols = () => [
      provider(),
      { key: "region", label: L("Region", "區域") },
      { key: "place", label: L("Location", "地點") },
      { key: "price_per_gpu", label: L("Per GPU-hour", "每 GPU 小時"), num: true, fmt: (v) => fmt.usd(v) },
      { key: "premium", label: L("Premium", "溢價"), num: true, fmt: (v) => (v == null ? "—" : "+" + fmt.pct(v)) },
    ];
    const regionRows = () => withPremium(current()).map((r) => ({ ...r, place: place(r) }));
    S.tableView($("p-map"), () => ({ cols: regionCols(), rows: regionRows(), sort: { key: "price_per_gpu", dir: 1 } }));
    S.tableView($("p-premium"), () => ({ cols: regionCols(), rows: regionRows(), sort: { key: "premium", dir: 1 } }));
    S.tableView($("p-classes"), () => ({
      rows: classFloors().map((o) => ({ label: classLabel(o.c), ...Object.fromEntries(P.map((p) => [p, o.f[p] || null])) })),
      cols: [{ key: "label", label: L("Machine class", "機型") }].concat(P.map((p) => ({
        key: p, label: NAME[p], num: true, sort: (r) => (r[p] ? r[p].price_per_gpu : null),
        fmt: (v) => (v ? h("span", {}, fmt.usd(v.price_per_gpu), h("span", { class: "sub", text: v.region })) : "—"),
      }))),
    }));
    S.tableView($("p-spot"), () => ({
      rows: spotRows(),
      sort: { key: "discount", dir: -1 },
      cols: [
        provider(),
        { key: "region", label: L("Region", "區域") }, { key: "sku", label: "SKU" },
        { key: "price_usd_hour_od", label: L("On demand /hr", "隨需/小時"), num: true, fmt: (v) => fmt.usd(v) },
        { key: "price_usd_hour_sp", label: L("Spot /hr", "Spot/小時"), num: true, fmt: (v) => fmt.usd(v) },
        { key: "discount", label: L("Discount", "折扣"), num: true, fmt: (v) => fmt.pct(v) },
      ],
    }));
    S.tableView($("p-catalog"), () => {
      const { models, best } = catalog(true);
      return {
        rows: models.map((m) => ({ model: m, ...Object.fromEntries(P.map((p) => [p, best[m + "|" + p] || null])) })),
        cols: [{ key: "model", label: L("Accelerator", "加速器") }].concat(P.map((p) => ({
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
    let raw;
    try {
      raw = await S.load("gpu");
      D = prepare(raw);
    } catch (e) {
      el.kpis.textContent = "";
      el.kpis.append(h("p", { class: "empty", text: L("The price data did not load (" + e.message + "). Reload to try again.",
        "價格資料載入失敗（" + e.message + "）。請重新整理再試一次。") }));
      return;
    }
    S.setGeo(raw.geo_zh);
    if (!el.cls.options.length) {
      for (const c of D.classes) el.cls.append(h("option", { value: c.id, text: c.label, "data-zh-text": c.label_zh }));
    }
    if (el.cont.options.length < 2) {
      for (const c of D.continents) el.cont.append(h("option", { value: c, text: c, "data-zh-text": S.geoZh(c) }));
    }
    S.translateAttrs(el.cls);
    S.translateAttrs(el.cont);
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
    if ("ResizeObserver" in window) {
      new ResizeObserver(() => { if (wantsSideways() !== sideways) drawClasses(); }).observe(el.classes);
    }
    S.onLang(render);
  }
  start();
})();
