"""Build the three pricing dashboards (docs/index.html, trends.html, cloud.html) and LATEST.md.

The dashboards are drawn in the browser from docs/data/gpu.json and cloud.json, which
export_data.py writes from the same functions the tests pin down; this module writes those
files, then the page around them: the filter row, the panes, and the methodology notes that
say how each comparison is made. LATEST.md is the plain-text summary for the repository, and
the README's few live numbers are refreshed in place from the same data.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from common import DOCS_DIR, REPO_ROOT, latest as latest_by_provider, load_general, weekly
import classes
import export_data
import insights
import labels
import regions
import theme
from theme import esc, panel

FLAGSHIP_ORDER = [
    "GB200", "B300", "B200", "H200", "H100", "MI300X", "A100-80GB", "A100",
    "L40S", "L4", "A10G", "A10", "T4", "V100",
]


def _chart(cid: str, label: str, size: str = "") -> str:
    cls = "chart" + (f" chart--{size}" if size else "")
    return f'<div class="{cls}" id="{cid}" role="img" aria-label="{esc(label)}"></div>'


def _seg(gid: str, label: str, options: list[tuple[str, str]]) -> str:
    buttons = "".join(f'<button type="button" data-value="{v}" aria-pressed="{str(i == 0).lower()}">'
                      f'{n}</button>' for i, (v, n) in enumerate(options))
    return (f'<div class="field"><span class="field__label" id="{gid}-l">{label}</span>'
            f'<div class="seg" id="{gid}" role="group" aria-labelledby="{gid}-l">{buttons}</div></div>')


def _select(sid: str, label: str, options: list[tuple[str, str]]) -> str:
    opts = "".join(f'<option value="{esc(v)}">{esc(n)}</option>' for v, n in options)
    return (f'<label class="field"><span class="field__label">{label}</span>'
            f'<select id="{sid}">{opts}</select></label>')


def _continents(g: dict) -> list[str]:
    cols = g["regions"]["cols"]
    i = cols.index("continent")
    return sorted({r[i] for r in g["regions"]["rows"] if r[i]})


def _class_options(g: dict) -> list[tuple[str, str]]:
    return [(c["id"], c["label"]) for c in g["classes"]]


# --------------------------------------------------------------------------- notes


def _method_note(g: dict) -> str:
    excluded = (f" {g['excluded']} price points across the history are excluded as implausible "
                "(under 5% of the same week's median for that provider, GPU and price type); the "
                "raw snapshots keep them." if g["excluded"] else "")
    par = (" Azure lists Spot for " + ", ".join(g["at_par"]) + " at the full pay-as-you-go price "
           "in every region; that is no discount, so those listings are left out of every spot "
           "comparison." if g["at_par"] else "")
    return f"""<div class="note"><h2>How prices are collected and compared</h2>
<p>Azure comes from the public Retail Prices API (pay-as-you-go and Spot, Linux), AWS from the
Vantage mirror of the official Price List (on-demand and spot, Linux) and Google Cloud from the
Cloud Billing Catalog API (on-demand and preemptible), re-collected every week since
{g['first_week']}.</p>
<p><b>Like for like.</b> AWS and Azure sell whole GPU machines, while Google bills the GPU and the
host's vCPUs and RAM separately. Each machine class names the machine a buyer would pick at each
cloud and prices it complete: instance price per GPU at AWS and Azure, and at Google the GPU plus
the vCPUs and RAM of the matching machine type at that family's rates (collected from 2026-12-23;
earlier weeks reuse those rates). The accelerator pane at the bottom still divides each provider's
own SKUs, so Google's bars there leave the host out.</p>
<p><b>Markets and regions.</b> A market is a country, with the United States split into East,
Central and West. Only full commercial regions count: AWS Local and Wavelength Zones, Azure edge and
Extended Zones and government clouds are in the dataset but not on this page, and same-metro dots
on the map are nudged apart so all three clouds stay visible. Google's Dynamic Workload Scheduler
prices, capacity you queue for or book for a fixed window, are kept out of every on-demand
comparison.{par} List prices only: negotiated and committed-use discounts are not reflected.{excluded}</p>
</div>"""


CORRECTIONS = """<div class="note"><h2>Corrections, November and December 2026</h2>
<p>Until the 2026-11-02 snapshot the tracker counted Google's DWS prices as on-demand, which made
Google look like the cheapest cloud for H100, H200 and B200. Its real on-demand H100 floor on
2026-11-02 was $9.80 per GPU-hour, not $4.20, against $6.88 at AWS and $6.98 at Azure: the most
expensive of the three, not the cheapest. Every snapshot has been re-labelled from the SKU
descriptions.</p>
<p>AWS's Trainium and Inferentia chips are missing from 2026-07-13 to 2026-11-02 because the
upstream dataset stopped counting them as accelerators; they are now counted from the instance
family. There is no snapshot for the week of 2026-10-05: the scheduled run never started. Azure
is missing for the weeks of 2026-11-30 and 2026-12-07: its price API rate-limited the run (HTTP
429) and nothing retried. The tracker now waits out rate limits, and a daily run collects any
provider still missing for the week.</p>
<p>Until 2026-12-23 the region counts included 67 AWS edge zones, the spot chart had no Google
bars because Google files spot prices under different SKU names, and Google's GPU prices were
compared without the host VM that AWS and Azure prices include.</p>
</div>"""


# --------------------------------------------------------------------------- GPU prices


def gpu_page(g: dict) -> str:
    conts = [("", "All continents")] + [(c, c) for c in _continents(g)]
    filters = ('<div class="filters" role="group" aria-label="Filters for every pane below">'
               + _select("f-class", "Machine class", _class_options(g))
               + _seg("f-type", "Price", [("ondemand", "On-demand"), ("spot", "Spot")])
               + _select("f-cont", "Continent", conts) + "</div>")
    market = panel(
        "Price by market", '<div id="market-table"></div>',
        sub='<span id="market-sub">Loading prices…</span>', span=7, pid="p-market", table=False,
        cls="rows-2",
        foot="Each cell is that cloud's cheapest full region in the market, per GPU-hour with the "
             "host included; a <b>+n</b> under it counts the other regions it sells from there. "
             "Select a market to find it on the map and in the premium strip.")
    body = f"""{filters}
<section class="bento" aria-label="Prices for the selected machine class">
  <div class="stats span-12" id="kpis" aria-live="polite"></div>
  {market}
  {panel("Where it is sold", _chart("c-map", "World map of the full regions that sell the selected machine, coloured by cloud", "map"),
         sub="Full regions selling the selected machine; hover a dot for its price.", span=5, pid="p-map")}
  {panel("Premium over the cheapest region", _chart("c-premium", "Each region's price above its cloud's cheapest region", "sm"),
         sub='<span id="premium-sub"></span>', span=5, pid="p-premium")}
  {panel("Like for like, every class", _chart("c-classes", "Cheapest price per GPU-hour for every machine class at each cloud"),
         sub="Cheapest full region per cloud for each reference machine, host included. The selected class is solid.",
         span=7, pid="p-classes")}
  {panel("Spot discount", _chart("c-spot", "Spot discount distribution by cloud for the selected accelerator"),
         sub='<span id="spot-sub"></span>', span=5, pid="p-spot",
         foot="Each dot is one machine in one region, priced spot against the same machine on demand.")}
  {panel("Every accelerator, each cloud's own SKUs", _chart("c-catalog", "Cheapest price per GPU-hour for every accelerator model at each cloud", "lg"),
         sub="The cheapest SKU and region per accelerator, divided by its GPU count.", span=12, pid="p-catalog",
         foot="<b>Not like for like.</b> Google's GPU SKUs exclude the host VM that AWS and Azure "
              "instance prices include; the class pane above prices whole machines.")}
</section>
<section class="notes" aria-label="Method and corrections">{_method_note(g)}{CORRECTIONS}</section>"""
    full = sum(p["full_regions"] for p in g["providers"].values())
    return theme.page(
        slug="index.html",
        title="GPU Cloud Prices by Region: AWS, Azure and Google Cloud",
        description=(f"Like-for-like GPU prices across AWS, Azure and Google Cloud in {full} full "
                     f"regions, re-collected weekly. Latest: week of {g['newest_week']}."),
        headline="What an hour of GPU costs, region by region",
        lede=("The same machine priced at all three clouds, host VM included, in every market they "
              "sell it. Pick a machine class; every pane below follows."),
        meta=(f"{g['latest_points']:,} GPU prices this week · {full} full regions · "
              f"{g['weeks']} weeks of history since {g['first_week']}"),
        body=body, scripts=("gpu.js",))


# --------------------------------------------------------------------------- trends


def trends_page(g: dict) -> str:
    models = [("all", "All accelerators")] + [(m, m) for m in insights.INDEX_MODELS]
    idx_filters = ('<div class="filters" role="group" aria-label="Filters for the price index">'
                   + _select("f-model", "Accelerator", models)
                   + _seg("f-ptype", "Price", [("ondemand", "On-demand"), ("spot", "Spot")])
                   + "</div>")
    kinds = [("", "All events"), ("launch", "Launches"), ("exit", "Exits")]
    tl_filters = ('<div class="filters filters--plain" role="group" aria-label="Filters for the '
                  'timeline">'
                  + _seg("f-kind", "Events", kinds)
                  + _seg("f-tprov", "Cloud", [("", "All"), ("AWS", "AWS"), ("Azure", "Azure"),
                                               ("GCP", "Google")]) + "</div>")
    body = f"""{idx_filters}
<section class="bento" aria-label="Price index">
  <div class="stats span-12" id="t-kpis" aria-live="polite"></div>
  {panel("Chained price index", _chart("c-index", "Chained matched-item price index by cloud, first week = 100", "lg"),
         sub="Same SKU, same region, week over week; 100 = each cloud's first collected week.", span=8, pid="p-index",
         foot="A week's step uses only prices listed in both that week and the one before, so a new region or SKU cannot move the line.")}
  {panel("What the index fixes", _chart("c-naive", "Naive median price against the chained index for each cloud", "lg"),
         sub="Naive median of whatever is listed (thin) against the chained index (solid).", span=4, pid="p-naive",
         foot="The median rises when dearer regions join, even if no price changed.")}
  {panel("Cheapest machine, week by week", '<div id="c-floors"></div>',
         sub="Cheapest full region per cloud for each machine class of the selected accelerator, per GPU-hour, host included.",
         span=12, pid="p-floors")}
  {panel("How often list prices change", _chart("c-changed", "Share of matched prices that changed each week, by cloud", "sm"),
         sub='<span id="changed-sub"></span>', span=12, pid="p-changed",
         foot="Share of the prices listed in both a week and the one before that changed between them.")}
</section>
<h2 class="section-title">Launches and exits</h2>
{tl_filters}
<section class="bento" aria-label="Launches and exits">
  {panel("Timeline", _chart("c-timeline", "Launch and exit events by week and cloud"),
         sub='<span id="tl-sub"></span>', span=7, pid="p-timeline",
         foot="Up triangles are launches, down triangles exits; a bigger mark holds more events.")}
  {panel("Event log", '<ol class="events" id="tl-list" tabindex="0" aria-label="Launch and exit events, newest first"></ol>',
         sub="Newest first.", span=5, pid="p-tl-list", table=False,
         foot="A launch is the first week a model, a full region, or a frontier model in a region appears after a cloud's first collected week; an exit is the last week it was listed before it disappeared.")}
</section>"""
    return theme.page(
        slug="trends.html",
        title="GPU Price Index and Launch Timeline: AWS, Azure and Google Cloud",
        description=("A chained matched-item price index for GPU list prices at AWS, Azure and "
                     "Google Cloud, the naive median it replaces, and every launch and exit seen "
                     "in the weekly snapshots."),
        headline="Which way GPU prices are moving",
        lede=("List prices almost never change; what changes is where GPUs are sold. A chained "
              "index separates the two, and the timeline shows the launches behind the moves."),
        meta=f"{g['weeks']} weekly snapshots since {g['first_week']} · newest week {g['newest_week']}",
        body=body, scripts=("trends.js",))


# --------------------------------------------------------------------------- cloud costs


def cloud_page(g: dict) -> str:
    gpu_opts = [("", "No GPUs")] + _class_options(g)
    calc = f"""<div class="filters filters--plain calc" role="group" aria-label="Workload">
  {_select("w-market", "Where", [("", "Anywhere: cheapest region")])}
  {_select("w-class", "GPU machine", gpu_opts)}
  <label class="field"><span class="field__label">GPUs</span><input type="number" id="w-gpus" min="0" max="4096" step="1" value="8" inputmode="numeric"></label>
  <label class="field"><span class="field__label">GPU hours</span><input type="number" id="w-gpu-hours" min="0" max="744" step="1" value="200" inputmode="numeric"></label>
  <label class="field"><span class="field__label">4 vCPU VMs</span><input type="number" id="w-vms" min="0" max="10000" step="1" value="4" inputmode="numeric"></label>
  <label class="field"><span class="field__label">VM hours</span><input type="number" id="w-vm-hours" min="0" max="744" step="1" value="730" inputmode="numeric"></label>
  <label class="field"><span class="field__label">Storage TB</span><input type="number" id="w-storage" min="0" max="100000" step="1" value="50" inputmode="decimal"></label>
  <label class="field"><span class="field__label">Egress TB</span><input type="number" id="w-egress" min="0" max="100000" step="1" value="10" inputmode="decimal"></label>
  {_seg("w-ptype", "Price", [("ondemand", "On-demand"), ("spot", "Spot")])}
</div>"""
    gen_filters = ('<div class="filters" role="group" aria-label="Filters for regional prices">'
                   + _seg("g-product", "Price", [("vm", "VM on-demand"), ("vm_spot", "VM spot"),
                                                 ("storage", "Storage"), ("egress", "Egress")])
                   + _select("g-cont", "Continent", [("", "All continents")]
                             + [(c, c) for c in _continents(g)])
                   + '<label class="field"><span class="field__label">Egress volume, TB / month'
                     '</span><input type="range" id="g-volume" min="0" max="7" step="1" value="3" '
                     'aria-valuetext="5 TB"><span class="field__hint" id="g-volume-out">5 TB</span>'
                     '</label></div>')
    body = f"""<h2 class="section-title">Workload calculator</h2>
<p class="section-lede">Describe a month of work: hours and egress per month, storage as the amount kept. Each cloud is priced in its cheapest region in the chosen market that sells every part of it.</p>
{calc}
<section class="bento" aria-label="Monthly cost of the workload">
  <div class="costs span-12" id="w-costs" aria-live="polite"></div>
  {panel("Cost breakdown", '<div id="w-breakdown"></div>', sub="Monthly list price of each part, in the region chosen for each cloud.",
         span=7, pid="p-breakdown", table=False)}
  {panel("Monthly total", _chart("c-total", "Monthly total of the workload at each cloud", "sm"),
         sub='<span id="w-total-sub"></span>', span=5, pid="p-total")}
  {panel("Where to run it", '<div id="w-rank"></div>', sub="The same workload in every market, each cloud in its cheapest region there that sells all of it.",
         span=12, pid="p-rank", table=False)}
</section>
<h2 class="section-title">General prices by region</h2>
{gen_filters}
<section class="bento" aria-label="General cloud prices by region">
  {panel("By market", _chart("c-general", "Price of the selected product in each market, one dot per cloud", "tall"),
         sub='<span id="g-sub"></span>', span=6, pid="p-general",
         foot="A line joins the cheapest and dearest cloud in each market.")}
  {panel("Every region", '<div class="field__row"><input type="search" id="g-search" placeholder="Filter regions" aria-label="Filter regions by name, city or country"></div><div class="fill" id="g-table"></div>',
         sub="Latest list prices in every full region. Egress is the average per GB at the volume above.", span=6, pid="p-gtable", table=False, cls="panel--fill")}
</section>
<section class="notes" aria-label="What the calculator prices">
<div class="note"><h2>What is priced</h2>
<p><b>VM:</b> a 4 vCPU / 16 GiB general-purpose machine, Linux: AWS m6i.xlarge, Azure D4s_v5 and
Google n2-standard-4, which Google bills as 4 N2 vCPUs and 16 GiB of N2 RAM. <b>Storage:</b> standard
object storage (S3 Standard, Azure Hot LRS block blob, Cloud Storage Standard) per GB-month with each
provider's volume tiers. <b>Egress:</b> internet data transfer out, with volume tiers. <b>GPU:</b> the
like-for-like machine classes from the GPU pages, per GPU-hour with the host included.</p>
</div>
<div class="note"><h2>What is not</h2>
<p>AWS gives 100 GB of internet egress a month free across the whole account; it is not in the
regional price list, so the calculator applies it, as Azure's free 100 GB is in Azure's list.
Requests, operations, inter-region transfer, disks, support plans, taxes and every negotiated or
committed-use discount are left out. Spot prices move; the calculator uses this week's list.</p>
</div></section>"""
    return theme.page(
        slug="cloud.html",
        title="Cloud Cost Calculator by Region: AWS, Azure and Google Cloud",
        description=("Price a month of GPU, VM, storage and egress at AWS, Azure and Google Cloud in "
                     "every market, from this week's list prices, with each provider's volume tiers."),
        headline="What a workload costs, cloud by cloud",
        lede=("GPU hours, general-purpose VMs, object storage and internet egress, priced from this "
              "week's lists in every market with each provider's volume tiers."),
        meta=f"General prices collected weekly since 2026-12-23 · GPU prices week of {g['newest_week']}",
        body=body, scripts=("cloud.js",))


# --------------------------------------------------------------------------- LATEST.md


def _ondemand_per_gpu(df: pd.DataFrame) -> pd.DataFrame:
    out = df[(df["price_type"] == "ondemand") & df["price_usd_per_gpu_hour"].notna()]
    return out[out["price_usd_per_gpu_hour"] > 0]


def latest_md(latest: pd.DataFrame, snapshot_date: str, n_excluded: int = 0,
              class_latest: pd.DataFrame | None = None) -> str:
    d = _ondemand_per_gpu(latest)
    d = d[d["gpu_model"].isin(FLAGSHIP_ORDER)]
    floor = (d.groupby(["gpu_model", "provider"])["price_usd_per_gpu_hour"]
              .min().unstack("provider").reindex(FLAGSHIP_ORDER).dropna(how="all"))
    lines = [
        f"# GPU pricing snapshot — week of {snapshot_date}",
        "",
        f"{len(latest):,} price points across AWS / Azure / GCP, "
        f"{regions.primary(regions.annotate(latest))['region'].nunique()} full regions.",
        "",
        "Cheapest on-demand **USD per GPU-hour** (across all regions):",
        "",
        "| GPU | " + " | ".join(floor.columns) + " |",
        "|---|" + "---|" * len(floor.columns),
    ]
    for model, row in floor.iterrows():
        cells = [f"${v:,.2f}" if pd.notna(v) else "—" for v in row]
        lines.append(f"| {model} | " + " | ".join(cells) + " |")
    if class_latest is not None and not class_latest.empty:
        c = class_latest[class_latest["price_type"] == "ondemand"]
        cf = (c.groupby(["class_id", "provider"])["price_per_gpu"].min()
               .unstack("provider").reindex([k.id for k in classes.CLASSES]).dropna(how="all"))
        label = {k.id: k.label for k in classes.CLASSES}
        lines += ["", "Like for like, host VM included: cheapest full region, **USD per "
                      "GPU-hour** for the same class of machine:", "",
                  "| Machine class | " + " | ".join(cf.columns) + " |",
                  "|---|" + "---|" * len(cf.columns)]
        for cid, row in cf.iterrows():
            cells = [f"${v:,.2f}" if pd.notna(v) else "—" for v in row]
            lines.append(f"| {label[cid]} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Google's Dynamic Workload Scheduler (DWS) prices, capacity you queue for or book for "
        "a fixed window, are not on-demand and are left out of these tables. The first table "
        "divides each provider's own SKUs by GPU count, so Google's figures there exclude the "
        "host VM that AWS and Azure instance prices include; the second prices whole "
        "machines.",
    ]
    if n_excluded:
        lines += ["", f"{n_excluded} price point{'s' if n_excluded != 1 else ''} in this "
                      "snapshot excluded as implausible (under 5% of the week's median for "
                      "that provider, GPU and price type)."]
    lines += ["", "_Auto-generated by the weekly pricing tracker._"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- README.md

_FACT = re.compile(r"(<!-- fact:(\w+) -->)(.*?)(<!-- /fact -->)", re.S)


def readme_facts(g: dict) -> dict[str, str]:
    """The README's live numbers, from the payload the pages render, so the two always agree."""
    full = sum(p["full_regions"] for p in g["providers"].values())
    facts = {
        "history": (f"**{g['history_points']:,} price points across {g['weeks']} weekly "
                    f"snapshots** (weeks of {g['first_week']} to {g['newest_week']})"),
        "week": f"{g['latest_points']:,} price points in {full} full regions",
    }
    cp = pd.DataFrame(g["class_prices"]["rows"], columns=g["class_prices"]["cols"])
    node = (cp[(cp["class_id"] == "8x-h100") & (cp["price_type"] == "ondemand")]
            .groupby("provider")["price_per_gpu"].min().sort_values())
    if len(node):
        name = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
        parts = [f"${v:,.2f} at {name.get(str(p), str(p))}" for p, v in node.items()]
        parts[0] = parts[0].replace(" at ", " per GPU-hour at ", 1)
        listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        facts["h100"] = f"{listed} (week of {g['newest_week']})"
    return facts


def update_readme(path: Path, facts: dict[str, str]) -> bool:
    """Rewrite the text between each <!-- fact:key --> and <!-- /fact --> pair and nothing else,
    line endings included. Returns whether the file changed."""
    if not path.exists():
        return False
    text = path.read_bytes().decode("utf-8")
    new = _FACT.sub(lambda m: m[1] + facts.get(m[2], m[3]) + m[4], text)
    if new == text:
        return False
    path.write_bytes(new.encode("utf-8"))
    return True


def build(history: pd.DataFrame) -> None:
    general_df = load_general()
    g = export_data.export(history, general_df)

    flagged = labels.implausible(history)
    marked = latest_by_provider(weekly(history.assign(implausible=flagged)))
    n_excluded_latest = int(marked["implausible"].sum())
    clean = weekly(history.loc[~flagged])
    latest = latest_by_provider(clean)
    class_latest = insights.latest_primary(classes.class_prices(clean, general_df))

    theme.write("index.html", gpu_page(g))
    theme.write("trends.html", trends_page(g))
    theme.write("cloud.html", cloud_page(g))
    (DOCS_DIR / "LATEST.md").write_text(
        latest_md(latest, clean["week_of"].max(), n_excluded_latest, class_latest),
        encoding="utf-8")
    print(f"summary -> {DOCS_DIR / 'LATEST.md'}")
    if update_readme(REPO_ROOT / "README.md", readme_facts(g)):
        print("live numbers -> README.md")


if __name__ == "__main__":
    from common import consolidate
    build(consolidate())
