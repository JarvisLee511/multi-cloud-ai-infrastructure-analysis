/* What a workload costs, cloud by cloud (cloud.html).
 * The calculator prices a month of GPU machines, VMs, object storage and internet egress at each
 * cloud, in its cheapest region (in the chosen market, or anywhere) that sells every part of it.
 * The second section maps the general prices themselves, market by market.
 *
 * GPU prices are the like-for-like class prices from gpu.json (per GPU-hour, host included);
 * VM, storage and egress come from cloud.json with each provider's volume tiers. AWS's
 * account-wide 100 GB of free egress is already a $0 first tier there. */
(function () {
  "use strict";
  const S = window.Site;
  const { h, fmt, dot, L, geo } = S;
  const P = S.PROVIDERS;
  const NAME = { AWS: "AWS", Azure: "Azure", GCP: "Google" };
  const usd0 = (v) => fmt.usd(v, 0); // whole dollars: two clouds $40 apart must not both read "$13.7K"
  const GB_PER_TB = 1024;
  const VOLUMES = [0.1, 1, 2, 5, 10, 50, 150, 500]; // TB of egress a month, for the slider
  const PARTS = [
    { key: "gpu", en: "GPU machines", zh: "GPU 機器", color: "@s4" },
    { key: "vm", en: "VMs", zh: "VM", color: "@s5" },
    { key: "storage", en: "Storage", zh: "儲存", color: "@s6" },
    { key: "egress", en: "Egress", zh: "對外流量", color: "@s7" },
  ];
  const PRODUCTS = {
    vm: { en: "VM on-demand", zh: "VM 隨需", unit: ["USD per hour", "美元/小時"], digits: 3 },
    vm_spot: { en: "VM spot", zh: "VM Spot", unit: ["USD per hour", "美元/小時"], digits: 3 },
    storage: { en: "Object storage", zh: "物件儲存", unit: ["USD per GB-month, first tier", "美元/GB-月，第一級距"], digits: 4 },
    egress: { en: "Internet egress", zh: "對外網路流量", unit: ["USD per GB, average", "美元/GB，平均"], digits: 4 },
  };
  const name = (x) => L(x.en, x.zh); // a part's or a product's name in the language on screen
  const unit = (prod) => L(prod.unit[0], prod.unit[1]);
  const $ = (id) => document.getElementById(id);
  const el = {
    where: $("w-market"), cls: $("w-class"), gpus: $("w-gpus"), gpuh: $("w-gpu-hours"), vms: $("w-vms"),
    vmh: $("w-vm-hours"), type: $("w-ptype"), tb: $("w-storage"), egress: $("w-egress"),
    costs: $("w-costs"), breakdown: $("w-breakdown"), total: $("c-total"), totalSub: $("w-total-sub"), rank: $("w-rank"),
    product: $("g-product"), cont: $("g-cont"), vol: $("g-volume"), volOut: $("g-volume-out"),
    general: $("c-general"), gSub: $("g-sub"), search: $("g-search"), gtable: $("g-table"),
  };
  const NUMS = { gpus: [0, 4096], gpuh: [0, 744], vms: [0, 10000], vmh: [0, 744], tb: [0, 100000], egress: [0, 100000] };
  const st = { where: "", cls: "8x-h100", gpus: 8, gpuh: 200, vms: 4, vmh: 730, type: "ondemand", tb: 50, egress: 10,
    product: "vm", cont: "", vol: 3, q: "" };
  let D = null;

  /* ---------------------------------------------------------------- data */
  function prepare(gpu, cloud) {
    const rows = S.objects(cloud.rows);
    const regions = new Map(rows.map((r) => [r.provider + "|" + r.region, r]));
    // Regions that sell GPU classes but have no general prices still count for GPU-only work.
    for (const r of S.objects(gpu.regions)) {
      const k = r.provider + "|" + r.region;
      if (!regions.has(k)) regions.set(k, { provider: r.provider, region: r.region, city: r.city, country: r.country,
        continent: r.continent, market: r.market, vm_ondemand: null, vm_spot: null, usd_per_gb_month: null,
        storage_tiers: null, egress_tiers: null });
    }
    const classPrice = new Map();
    for (const r of S.objects(gpu.class_prices)) {
      classPrice.set([r.class_id, r.provider, r.region, r.price_type].join("|"), r.price_per_gpu);
    }
    const markets = new Map();
    for (const r of regions.values()) if (r.market) markets.set(r.market, r.continent);
    return {
      gpu, cloud, classPrice, regions: Array.from(regions.values()),
      markets: Array.from(markets, ([market, continent]) => ({ market, continent }))
        .sort((a, b) => a.continent.localeCompare(b.continent) || a.market.localeCompare(b.market)),
      classes: new Map(gpu.classes.map((c) => [c.id, c])),
    };
  }

  function tiered(tiers, volume) {
    let cost = 0;
    for (let i = 0; i < tiers.length; i++) {
      const [start, price] = tiers[i];
      const end = i + 1 < tiers.length ? tiers[i + 1][0] : Infinity;
      if (volume <= start) break;
      cost += (Math.min(volume, end) - start) * price;
    }
    return cost;
  }

  /* ---------------------------------------------------------------- the calculator */
  function workload() {
    const c = st.cls ? D.classes.get(st.cls) : null;
    return { ...st, needsGpu: !!c && st.gpus > 0 && st.gpuh > 0, cls: c };
  }
  function regionCost(r, w) {
    const parts = { gpu: 0, vm: 0, storage: 0, egress: 0 };
    const missing = [];
    let machines = 0, machine = null;
    if (w.needsGpu) {
      machine = w.cls.machines[r.provider];
      const ppg = D.classPrice.get([w.cls.id, r.provider, r.region, w.type].join("|"));
      if (ppg == null || !machine) missing.push("gpu");
      else {
        machines = Math.ceil(w.gpus / machine.gpus); // machines are rented whole
        parts.gpu = ppg * machines * machine.gpus * w.gpuh;
      }
    }
    if (w.vms > 0 && w.vmh > 0) {
      const p = w.type === "spot" ? r.vm_spot : r.vm_ondemand;
      if (p == null) missing.push("vm"); else parts.vm = p * w.vms * w.vmh;
    }
    if (w.tb > 0) {
      if (!r.storage_tiers) missing.push("storage"); else parts.storage = tiered(r.storage_tiers, w.tb * GB_PER_TB);
    }
    if (w.egress > 0) {
      if (!r.egress_tiers) missing.push("egress"); else parts.egress = tiered(r.egress_tiers, w.egress * GB_PER_TB);
    }
    const total = parts.gpu + parts.vm + parts.storage + parts.egress;
    return { region: r, parts, total, missing, machines, machine };
  }
  /* The cloud's cheapest region for the workload, or why there is none: the parts no region in
   * scope sells at all, or, when each part is sold somewhere, that no one region sells them all. */
  function cheapest(p, market, w) {
    let best = null, regions = 0;
    const offered = new Set(), needed = new Set();
    for (const r of D.regions) {
      if (r.provider !== p || (market && r.market !== market)) continue;
      regions += 1;
      const c = regionCost(r, w);
      for (const k of ["gpu", "vm", "storage", "egress"]) {
        const needs = k === "gpu" ? w.needsGpu : k === "vm" ? w.vms > 0 && w.vmh > 0 : k === "storage" ? w.tb > 0 : w.egress > 0;
        if (needs) { needed.add(k); if (!c.missing.includes(k)) offered.add(k); }
      }
      if (c.missing.length) continue;
      if (!best || c.total < best.total) best = c;
    }
    if (best) return best;
    const absent = Array.from(needed).filter((k) => !offered.has(k));
    const machine = w.needsGpu ? w.cls.machines[p] : null;
    return { region: null, regions, missing: absent, noMachine: w.needsGpu && !machine,
      notOnDemand: machine && w.type === "ondemand" && !machine.sold.includes("ondemand") ? machine : null };
  }
  const MISSING = {
    gpu: ["this GPU machine", "這款 GPU 機器"], vm: ["the 4 vCPU VM", "4 vCPU VM"],
    storage: ["object storage", "物件儲存"], egress: ["internet egress", "對外網路流量"],
  };
  function why(res, market, p) {
    const where = market ? " in " + market : "";
    const none = market ? geo(market) + "沒有" : "沒有"; // "日本沒有…" / "沒有…"
    if (res.noMachine) {
      const c = classShort(D.classes.get(st.cls));
      return L(NAME[p] + " sells no " + c + " machine", NAME[p] + " 沒有販售 " + c + " 機器");
    }
    if (res.notOnDemand) { // Google starts some of its machines only in these ways (classes.py)
      const c = classShort(D.classes.get(st.cls));
      return res.notOnDemand.sold.includes("reserved")
        ? L(NAME[p] + " has no on-demand sale of its " + c + " machine: Spot, queued (DWS) or reserved only", NAME[p] + " 的 " + c + " 機器沒有隨需販售：只能用 Spot、排隊取得（DWS）或預留")
        : L(NAME[p] + " has no on-demand sale of its " + c + " machine: Spot or queued (DWS) only", NAME[p] + " 的 " + c + " 機器沒有隨需販售：只能用 Spot 或排隊取得（DWS）");
    }
    if (!res.regions) return L(NAME[p] + " has no full region" + where, NAME[p] + (market ? " 在" + geo(market) : " ") + "沒有正式區域");
    if (!res.missing.length) return L("No single region" + where + " sells every part", none + "單一區域能提供所有項目");
    const spot = st.type === "spot" && res.missing.some((m) => m === "gpu" || m === "vm");
    return L("No region" + where + " sells " + res.missing.map((m) => MISSING[m][0]).join(" or ") + (spot ? " at spot" : ""),
      none + "區域" + (spot ? "以 Spot " : "") + "販售" + res.missing.map((m) => MISSING[m][1]).join("或"));
  }

  function regionLabel(r) {
    return r.region + (r.city ? " · " + r.city : "");
  }
  function renderCosts(res) {
    el.costs.textContent = "";
    const ok = P.filter((p) => res[p].region);
    const low = ok.length ? Math.min(...ok.map((p) => res[p].total)) : null;
    for (const p of P) {
      const r = res[p];
      const best = r.region && r.total === low;
      const tile = h("div", { class: "cost", "data-best": best ? "true" : null },
        h("p", { class: "stat__label" }, dot(p), NAME[p], best && ok.length > 1 ? h("span", { class: "tag", text: L("Lowest", "最低") }) : null));
      if (!r.region) {
        tile.append(h("p", { class: "cost__total cost__total--none", text: "—" }),
          h("p", { class: "cost__where", text: why(r, st.where, p) }));
      } else {
        tile.append(
          h("p", { class: "cost__total" }, usd0(r.total), h("span", { class: "stat__unit", text: L(" / month", " / 月") })),
          h("p", { class: "cost__where", text: regionLabel(r.region) + " · " + geo(r.region.market) }),
          h("p", { class: "cost__where", text: best
            ? (ok.length > 1 ? L("Lowest of the three", "三家中最低") : L("Only cloud that can run it", "唯一能跑這份工作的雲端"))
            : L("+" + fmt.pct(r.total / low - 1, 0) + " over the lowest", "比最低多 " + fmt.pct(r.total / low - 1, 0)) }));
      }
      el.costs.append(tile);
    }
  }
  /* "8x A100 80GB node" -> "8x A100 80GB": the words before the first lower-case one. */
  function classShort(c) {
    const out = [];
    for (const word of c.label.split(" ")) { if (/^[a-z]+$/.test(word)) break; out.push(word); }
    return out.join(" ");
  }
  /* ... and without the count: "A100 80GB". */
  function gpuName(c) { return classShort(c).split(" ").slice(1).join(" "); }
  function partLabel(key, w) {
    const hours = (n) => fmt.num(n) + L(" h", " 小時");
    if (key === "gpu") {
      if (!w.needsGpu) return st.cls ? L("No GPU hours", "沒有 GPU 時數") : L("No GPUs", "不使用 GPU");
      return fmt.num(w.gpus) + " × " + gpuName(w.cls) + " · " + hours(w.gpuh);
    }
    if (key === "vm") return w.vms > 0 && w.vmh > 0 ? fmt.num(w.vms) + " × 4 vCPU VM · " + hours(w.vmh) : L("No VMs", "不使用 VM");
    if (key === "storage") {
      const tb = fmt.num(w.tb, w.tb % 1 ? 1 : 0) + " TB";
      return w.tb > 0 ? L(tb + " stored", "儲存 " + tb) : L("No storage", "不使用儲存");
    }
    const tb = fmt.num(w.egress, w.egress % 1 ? 1 : 0) + " TB";
    return w.egress > 0 ? L(tb + " out to the internet", "對外傳輸 " + tb) : L("No egress", "沒有對外流量");
  }
  function renderBreakdown(res, w) {
    const rows = [{ key: "region", label: L("Region", "區域") }]
      .concat(PARTS.map((x) => ({ key: x.key, label: name(x), sub: partLabel(x.key, w) })), [{ key: "total", label: L("Total", "總計") }]);
    const cols = [{ key: "label", label: L("Part", "項目"), sortable: false, fmt: (v, row) => {
      const out = h("span", {}, v);
      if (row.sub) out.append(h("span", { class: "sub", text: row.sub }));
      return out;
    } }].concat(P.map((p) => ({
      key: p, num: true, sortable: false, head: h("span", { class: "th-prov" }, dot(p), NAME[p]),
      fmt: (v, row) => {
        const r = res[p];
        if (!r.region) return h("span", { class: "dash", text: "—" });
        if (row.key === "region") return h("span", {}, r.region.region, h("span", { class: "sub", text: geo(r.region.market) }));
        if (row.key === "total") return h("b", { text: usd0(r.total) });
        const v2 = r.parts[row.key];
        if (row.key === "gpu" && w.needsGpu && r.machines) {
          /* Machine names break after "." and "_" (p5.|48xlarge, Standard_|ND96isr_|H100_|v5). */
          const parts = r.machine.name.replace(/([._])/g, "$1\n").split("\n");
          const nm = parts.flatMap((s, i) => (i ? [h("wbr"), s] : [s]));
          return h("span", {}, usd0(v2), h("span", { class: "sub" }, r.machines + " × ", nm));
        }
        return usd0(v2);
      },
    })));
    S.table(el.breakdown, { cols, rows, free: true,
      caption: L("Monthly cost of each part of the workload at each cloud", "各雲端工作負載各項目的每月費用") });
  }
  function drawTotal(res) {
    const ok = P.filter((p) => res[p].region);
    const spot = st.type === "spot";
    el.totalSub.textContent = ok.length
      ? L("Each cloud's cheapest region " + (st.where ? "in " + st.where : "anywhere") + " that sells every part, " + (spot ? "at spot" : "on demand") + ".",
        "各雲端在" + (st.where ? geo(st.where) : "所有地點") + "能提供所有項目的最便宜區域，" + (spot ? "Spot" : "隨需") + "價格。")
      : L("No cloud sells every part of this workload " + (st.where ? "in " + st.where : "anywhere") + ".",
        (st.where ? "在" + geo(st.where) : "") + "沒有雲端能提供這份工作負載的所有項目。");
    S.plot(el.total, () => {
      if (!ok.length) return null;
      const y = ok.map((p) => NAME[p]);
      return {
        data: PARTS.map((part) => ({
          type: "bar", orientation: "h", name: name(part), y, x: ok.map((p) => res[p].parts[part.key]),
          marker: { color: part.color, line: { color: "@panel", width: 2 } },
          customdata: ok.map((p) => [regionLabel(res[p].region)]),
          hovertemplate: "%{y} · " + name(part) + " <b>$%{x:,.0f}</b><br>%{customdata[0]}<extra></extra>",
        })),
        layout: {
          barmode: "stack", bargap: 0.5, barcornerradius: 4, hovermode: "closest",
          legend: { traceorder: "normal" },
          margin: { l: 8, r: 84, t: 28, b: 8 },
          xaxis: { tickprefix: "$", tickformat: "~s", rangemode: "tozero" },
          yaxis: { autorange: "reversed", showgrid: false, tickfont: { family: S.tok("font-sans"), size: 12, color: "@ink" } },
          annotations: ok.map((p) => ({ x: res[p].total, y: NAME[p], xanchor: "left", xshift: 6, showarrow: false,
            text: usd0(res[p].total), font: { family: S.tok("font-mono"), size: 12, color: "@ink" } })),
        },
      };
    });
  }
  function renderRank(w) {
    const rows = [];
    for (const m of D.markets) {
      const row = { market: m.market, continent: m.continent };
      let low = null;
      for (const p of P) {
        const r = cheapest(p, m.market, w);
        row[p] = r.region ? r : null;
        if (r.region && (low == null || r.total < low)) low = r.total;
      }
      if (low == null) continue;
      row.low = low;
      row.n = P.filter((p) => row[p]).length;
      rows.push(row);
    }
    const allLow = rows.length ? Math.min(...rows.map((r) => r.low)) : null;
    const cell = () => (v, row) => {
      if (!v) return h("span", { class: "dash", text: "—" });
      const out = h("span", {}, usd0(v.total));
      if (v.total === row.low && row.n > 1) out.append(h("span", { class: "tag", text: L("LOW", "最低") }));
      out.append(h("span", { class: "sub", text: v.region.region }));
      return out;
    };
    S.table(el.rank, {
      rows, sort: { key: "low", dir: 1 },
      caption: L("Monthly cost of the workload in every market at each cloud", "各市場中各雲端的工作負載每月費用"),
      empty: L("No market sells every part of this workload.", "沒有市場能提供這份工作負載的所有項目。"),
      rowAttrs: (row) => ({ class: "is-clickable", tabindex: "0", "data-market": row.market, "aria-selected": row.market === st.where ? "true" : null,
        onclick: () => setWhere(row.market === st.where ? "" : row.market),
        onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setWhere(row.market === st.where ? "" : row.market); } } }),
      cols: [
        { key: "market", label: L("Market", "市場"), sort: (row) => geo(row.market),
          fmt: (v, row) => h("span", {}, geo(v), h("span", { class: "sub", text: geo(row.continent) })) },
      ].concat(P.map((p) => ({ key: p, num: true, head: h("span", { class: "th-prov" }, dot(p), NAME[p]),
        sort: (row) => (row[p] ? row[p].total : null), fmt: cell(p) })), [
        { key: "low", label: L("Lowest", "最低"), num: true, fmt: (v) => usd0(v) },
        { key: "vs", label: L("Over the cheapest market", "高於最便宜市場"), num: true, sort: (row) => row.low,
          fmt: (v, row) => (row.low === allLow ? L("cheapest", "最便宜") : "+" + fmt.pct(row.low / allLow - 1, 0)) },
      ]),
    });
  }
  function setWhere(m) {
    st.where = m;
    el.where.value = m;
    renderCalc();
  }

  function renderCalc() {
    const w = workload();
    el.gpus.disabled = el.gpuh.disabled = !st.cls;
    const res = {};
    for (const p of P) res[p] = cheapest(p, st.where, w);
    renderCosts(res);
    renderBreakdown(res, w);
    drawTotal(res);
    renderRank(w);
    S.tableView($("p-total"), () => ({
      rows: P.filter((p) => res[p].region).map((p) => ({ provider: p, region: res[p].region.region, ...res[p].parts, total: res[p].total })),
      cols: [{ key: "provider", label: L("Cloud", "雲端"), fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
        { key: "region", label: L("Region", "區域") }]
        .concat(PARTS.map((x) => ({ key: x.key, label: name(x), num: true, fmt: (v) => usd0(v) })),
          [{ key: "total", label: L("Total", "總計"), num: true, fmt: (v) => usd0(v) }]),
      sort: { key: "total", dir: 1 },
    }));
    S.state.set({
      where: st.where || null, class: st.cls === "8x-h100" ? null : st.cls || "none",
      gpus: st.gpus === 8 ? null : st.gpus, gpuh: st.gpuh === 200 ? null : st.gpuh,
      vms: st.vms === 4 ? null : st.vms, vmh: st.vmh === 730 ? null : st.vmh,
      type: st.type === "ondemand" ? null : st.type, tb: st.tb === 50 ? null : st.tb, egress: st.egress === 10 ? null : st.egress,
    });
  }

  /* ---------------------------------------------------------------- general prices */
  function volumeTb() { return VOLUMES[st.vol]; }
  function gval(r) {
    if (st.product === "vm") return r.vm_ondemand;
    if (st.product === "vm_spot") return r.vm_spot;
    if (st.product === "storage") return r.usd_per_gb_month;
    if (!r.egress_tiers) return null;
    const gb = volumeTb() * GB_PER_TB;
    return tiered(r.egress_tiers, gb) / gb;
  }
  function inScope(r) { return !st.cont || r.continent === st.cont; }
  function generalRows() {
    return D.regions.filter((r) => inScope(r) && (r.vm_ondemand != null || r.storage_tiers || r.egress_tiers));
  }
  function drawGeneral() {
    const prod = PRODUCTS[st.product];
    const per = new Map(); // market -> {provider -> {value, region}}
    for (const r of generalRows()) {
      const v = gval(r);
      if (v == null) continue;
      if (!per.has(r.market)) per.set(r.market, {});
      const m = per.get(r.market);
      if (!m[r.provider] || v < m[r.provider].value) m[r.provider] = { value: v, region: r };
    }
    const markets = Array.from(per.keys()).sort((a, b) => {
      const lo = (m) => Math.min(...Object.values(per.get(m)).map((x) => x.value));
      return lo(a) - lo(b) || a.localeCompare(b);
    });
    const vol = fmt.num(volumeTb(), volumeTb() < 1 ? 1 : 0);
    const egress = st.product === "egress";
    el.gSub.textContent = markets.length
      ? L(prod.en + (egress ? " at " + vol + " TB a month" : "") + ", " + unit(prod) + ": each cloud's cheapest region in " + markets.length + " markets, cheapest market first.",
        prod.zh + (egress ? "（每月 " + vol + " TB）" : "") + "，" + unit(prod) + "：" + markets.length + " 個市場中各雲端最便宜的區域，最便宜的市場排最前面。")
      : L("No prices for this selection.", "這個條件下沒有價格。");
    el.general.style.height = Math.max(18, markets.length * 1.2 + 6) + "rem";
    S.plot(el.general, () => {
      if (!markets.length) return null;
      const span = { x: [], y: [] };
      for (const m of markets) {
        const vals = Object.values(per.get(m)).map((x) => x.value);
        if (vals.length > 1) { span.x.push(Math.min(...vals), Math.max(...vals), null); span.y.push(geo(m), geo(m), null); }
      }
      return {
        data: [{ type: "scatter", mode: "lines", x: span.x, y: span.y, line: { color: "@axis", width: 2 }, hoverinfo: "skip", showlegend: false }]
          .concat(P.map((p) => {
            const ms = markets.filter((m) => per.get(m)[p]);
            return {
              type: "scatter", mode: "markers", name: NAME[p], meta: { provider: p }, y: ms.map(geo), x: ms.map((m) => per.get(m)[p].value),
              marker: { color: S.PROVIDER_TOKEN[p], size: 10, line: { color: "@panel", width: 2 } },
              customdata: ms.map((m) => [regionLabel(per.get(m)[p].region)]),
              hovertemplate: NAME[p] + " <b>$%{x:." + prod.digits + "f}</b><br>%{customdata[0]}<extra>%{y}</extra>",
            };
          })),
        layout: {
          margin: { l: 8, r: 16, t: 28, b: 8 },
          // A dot plot encodes position, not length: the axis fits the prices instead of starting at $0.
          xaxis: { tickprefix: "$", title: { text: unit(prod) }, zeroline: false },
          yaxis: { type: "category", categoryorder: "array", categoryarray: markets.map(geo), autorange: "reversed", showgrid: true,
            tickfont: { family: S.tok("font-sans"), size: 12 } },
        },
      };
    });
  }
  function renderGeneralTable() {
    const q = st.q.trim().toLowerCase();
    const rows = generalRows().filter((r) => !q || [r.region, r.city, r.country, r.market, NAME[r.provider], S.geoZh(r.country), S.geoZh(r.market)]
      .some((x) => x && x.toLowerCase().includes(q)))
      .map((r) => ({ ...r, egress_avg: r.egress_tiers ? (() => { const gb = volumeTb() * GB_PER_TB; return tiered(r.egress_tiers, gb) / gb; })() : null }));
    const key = { vm: "vm_ondemand", vm_spot: "vm_spot", storage: "usd_per_gb_month", egress: "egress_avg" }[st.product];
    const money = (d) => (v) => (v == null ? h("span", { class: "dash", text: "—" }) : fmt.usd(v, d));
    S.table(el.gtable, {
      rows, sort: { key, dir: 1 },
      caption: L("Latest general prices in every full region", "各正式區域的最新一般價格"),
      empty: L("No region matches.", "沒有符合的區域。"),
      cols: [
        { key: "region", label: L("Region", "區域"), sort: (r) => NAME[r.provider] + " " + r.region,
          fmt: (v, r) => h("span", {}, h("span", { class: "lead" }, dot(r.provider), v),
            h("span", { class: "sub", text: [NAME[r.provider], r.city, geo(r.market)].filter(Boolean).join(" · ") })) },
        { key: "vm_ondemand", label: L("VM /h", "VM/小時"), num: true, fmt: money(3) },
        { key: "vm_spot", label: L("Spot /h", "Spot/小時"), num: true, fmt: money(3) },
        { key: "usd_per_gb_month", label: L("Store /GB", "儲存/GB"), num: true, fmt: money(4) },
        { key: "egress_avg", label: L("Egress /GB", "流量/GB"), num: true, fmt: money(4) },
      ],
    });
  }
  function renderGeneral() {
    const vol = volumeTb();
    const text = fmt.num(vol, vol < 1 ? 1 : 0) + " TB";
    el.volOut.textContent = text;
    el.vol.setAttribute("aria-valuetext", text);
    drawGeneral();
    renderGeneralTable();
    S.refreshTables();
    S.state.set({ product: st.product === "vm" ? null : st.product, cont: st.cont || null, vol: st.vol === 3 ? null : st.vol });
  }

  /* ---------------------------------------------------------------- controls */
  function num(input, key) {
    const [lo, hi] = NUMS[key];
    const v = Number(input.value);
    return Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : 0;
  }
  /* Markets come from the data, so their Chinese names are set here and swapped like the rest. */
  function fillMarkets() {
    if (el.where.options.length > 1) return;
    const groups = new Map();
    for (const m of D.markets) {
      if (!groups.has(m.continent)) groups.set(m.continent, h("optgroup", { label: m.continent, "data-zh-label": S.geoZh(m.continent) }));
      groups.get(m.continent).append(h("option", { value: m.market, text: m.market, "data-zh-text": S.geoZh(m.market) }));
    }
    for (const g of groups.values()) el.where.append(g);
    S.translateAttrs(el.where);
  }
  function readState() {
    const g = (k) => S.state.get(k);
    if (D.markets.some((m) => m.market === g("where"))) st.where = g("where");
    if (g("class") === "none") st.cls = "";
    else if (D.classes.has(g("class"))) st.cls = g("class");
    for (const k of ["gpus", "gpuh", "vms", "vmh", "tb", "egress"]) {
      const v = Number(g(k));
      if (g(k) != null && Number.isFinite(v)) st[k] = Math.min(NUMS[k][1], Math.max(NUMS[k][0], v));
    }
    if (g("type") === "spot") st.type = "spot";
    if (PRODUCTS[g("product")]) st.product = g("product");
    if (Array.from(el.cont.options).some((o) => o.value && o.value === g("cont"))) st.cont = g("cont");
    const vi = Number(g("vol"));
    if (g("vol") != null && Number.isInteger(vi) && vi >= 0 && vi < VOLUMES.length) st.vol = vi;
  }
  function writeControls() {
    el.where.value = st.where;
    el.cls.value = st.cls;
    for (const k of ["gpus", "gpuh", "vms", "vmh", "tb", "egress"]) el[k].value = String(st[k]);
    S.segSet(el.type, st.type);
    S.segSet(el.product, st.product);
    el.cont.value = st.cont;
    el.vol.value = String(st.vol);
  }
  function bind() {
    let timer = 0;
    const later = () => { clearTimeout(timer); timer = setTimeout(renderCalc, 120); };
    for (const k of ["gpus", "gpuh", "vms", "vmh", "tb", "egress"]) {
      el[k].addEventListener("input", () => { st[k] = num(el[k], k); later(); });
      el[k].addEventListener("change", () => { st[k] = num(el[k], k); el[k].value = String(st[k]); renderCalc(); });
    }
    el.where.addEventListener("change", () => { st.where = el.where.value; renderCalc(); });
    el.cls.addEventListener("change", () => { st.cls = el.cls.value; renderCalc(); });
    S.seg(el.type, (v) => { st.type = v; renderCalc(); });
    S.seg(el.product, (v) => { st.product = v; renderGeneral(); });
    el.cont.addEventListener("change", () => { st.cont = el.cont.value; renderGeneral(); });
    el.vol.addEventListener("input", () => { st.vol = Number(el.vol.value); renderGeneral(); });
    el.search.addEventListener("input", () => { st.q = el.search.value; renderGeneralTable(); });
    S.tableView($("p-general"), () => {
      const rows = [];
      for (const r of generalRows()) { const v = gval(r); if (v != null) rows.push({ ...r, value: v }); }
      return {
        rows, sort: { key: "value", dir: 1 },
        cols: [{ key: "market", label: L("Market", "市場"), fmt: (v) => geo(v) },
          { key: "provider", label: L("Cloud", "雲端"), fmt: (v) => h("span", { class: "th-prov" }, dot(v), NAME[v]) },
          { key: "region", label: L("Region", "區域") },
          { key: "value", label: name(PRODUCTS[st.product]), num: true, fmt: (v) => fmt.usd(v, PRODUCTS[st.product].digits) }],
      };
    });
  }

  async function start() {
    try {
      const [gpu, cloud] = await Promise.all([S.load("gpu"), S.load("cloud")]);
      D = prepare(gpu, cloud);
      S.setGeo(gpu.geo_zh);
    } catch (e) {
      el.costs.append(h("p", { class: "empty", text: L("The price data did not load (" + e.message + "). Reload to try again.",
        "價格資料載入失敗（" + e.message + "）。請重新整理再試一次。") }));
      return;
    }
    fillMarkets();
    readState();
    writeControls();
    bind();
    renderCalc();
    renderGeneral();
    S.onLang(() => { renderCalc(); renderGeneral(); });
  }
  start();
})();
