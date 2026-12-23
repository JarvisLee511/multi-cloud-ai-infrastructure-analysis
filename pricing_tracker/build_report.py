"""Build the auto-updating GPU pricing report (docs/index.html + docs/LATEST.md).

Two kinds of comparison, labelled as such on the page: per-GPU prices of each provider's own
SKUs (where Google's figures exclude the host VM that AWS and Azure instance prices include),
and like-for-like prices of whole reference machines (classes.py), which include it.
"""
from __future__ import annotations

import pandas as pd
import plotly.express as px

from common import DOCS_DIR, latest as latest_by_provider, load_general, weekly
import classes
import insights
import labels
import regions
import theme
# Spread per-provider dots that share a metro so all three stay visible.
MAP_JITTER = {"AWS": (0.9, -1.6), "Azure": (-0.9, 0.0), "GCP": (0.9, 1.6)}

COLORS = theme.PROVIDER
FLAGSHIP_ORDER = [
    "GB200", "B300", "B200", "H200", "H100", "MI300X", "A100-80GB", "A100",
    "L40S", "L4", "A10G", "A10", "T4", "V100",
]
HISTORY_MODELS = ["H200", "H100", "A100", "L4", "T4"]


def _ondemand_per_gpu(df: pd.DataFrame) -> pd.DataFrame:
    out = df[(df["price_type"] == "ondemand") & df["price_usd_per_gpu_hour"].notna()]
    return out[out["price_usd_per_gpu_hour"] > 0]


def _region_stats(latest: pd.DataFrame) -> pd.DataFrame:
    """Per provider+region: GPU SKU breadth and cheapest flagship prices."""
    od = latest[latest["price_type"] == "ondemand"]
    stats = od.groupby(["provider", "region"]).agg(
        n_skus=("sku", "nunique"),
        n_models=("gpu_model", "nunique"),
        models=("gpu_model", lambda s: ", ".join(sorted(s.unique()))),
    ).reset_index()
    for model in ("H100", "A100"):
        d = od[(od["gpu_model"] == model) & od["price_usd_per_gpu_hour"].notna()]
        floor = (d.groupby(["provider", "region"])["price_usd_per_gpu_hour"]
                  .min().rename(f"min_{model.lower()}"))
        stats = stats.merge(floor, on=["provider", "region"], how="left")
    return stats


def fig_map(latest: pd.DataFrame):
    d = regions.primary(regions.annotate(_region_stats(latest))).dropna(subset=["lat", "lon"])
    d = d.copy()
    for provider, (dlat, dlon) in MAP_JITTER.items():
        mask = d["provider"] == provider
        d.loc[mask, "lat"] += dlat
        d.loc[mask, "lon"] += dlon
    d["hover"] = (
        d["city"] + ", " + d["country"] + " (" + d["region"] + ")<br>" +
        d["n_skus"].astype(str) + " GPU SKUs · " +
        d["n_models"].astype(str) + " accelerator models<br>cheapest H100: " +
        d["min_h100"].map(lambda v: f"${v:,.2f}/GPU-hr" if pd.notna(v) else "—") +
        " · A100: " +
        d["min_a100"].map(lambda v: f"${v:,.2f}/GPU-hr" if pd.notna(v) else "—")
    )
    fig = px.scatter_geo(
        d, lat="lat", lon="lon", color="provider", size="n_skus",
        size_max=22, color_discrete_map=COLORS, custom_data=["hover"],
        title="Where the GPUs are — every cloud region selling GPU compute "
              "(dot size = GPU SKU breadth)",
    )
    fig.update_traces(hovertemplate="%{customdata[0]}<extra></extra>")
    fig.update_geos(
        projection_type="natural earth", showcountries=True,
        countrycolor="#d0d7de", landcolor="#eef1f4", showland=True,
    )
    fig.update_layout(legend=dict(orientation="h", y=1.06), height=540,
                      margin=dict(l=10, r=10, t=70, b=10))
    return fig


def fig_continent(latest: pd.DataFrame):
    d = regions.primary(regions.annotate(_region_stats(latest)))
    agg = d.groupby(["continent", "provider"], as_index=False)["region"].count()
    order = (agg.groupby("continent")["region"].sum()
                .sort_values(ascending=False).index.tolist())
    fig = px.bar(
        agg, x="continent", y="region", color="provider", barmode="group",
        color_discrete_map=COLORS, category_orders={"continent": order},
        labels={"region": "regions with GPU compute", "continent": "", "provider": ""},
        title="Regional distribution — GPU-equipped regions per continent",
    )
    fig.update_layout(legend=dict(orientation="h", y=1.08), height=420)
    return fig


def fig_latest_floor(latest: pd.DataFrame):
    d = _ondemand_per_gpu(latest)
    d = d[d["gpu_model"].isin(FLAGSHIP_ORDER)]
    floor = (d.groupby(["gpu_model", "provider"], as_index=False)
              ["price_usd_per_gpu_hour"].min())
    fig = px.bar(
        floor, x="gpu_model", y="price_usd_per_gpu_hour", color="provider",
        barmode="group", color_discrete_map=COLORS,
        category_orders={"gpu_model": FLAGSHIP_ORDER},
        labels={"price_usd_per_gpu_hour": "USD / GPU-hour (cheapest region)",
                "gpu_model": "", "provider": ""},
        title="Cheapest on-demand price per GPU-hour, by accelerator and provider",
    )
    fig.update_layout(legend=dict(orientation="h", y=1.08), height=480)
    return fig


def fig_spot_discount(latest: pd.DataFrame):
    pair = insights.spot_pairs(latest)
    pair = pair[pair["gpu_model"].isin(HISTORY_MODELS)]
    med = pair.groupby(["gpu_model", "provider"], as_index=False)["discount"].median()
    fig = px.bar(
        med, x="gpu_model", y="discount", color="provider", barmode="group",
        color_discrete_map=COLORS, category_orders={"gpu_model": HISTORY_MODELS},
        labels={"discount": "Median spot discount vs on-demand", "gpu_model": "", "provider": ""},
        title="Spot / preemptible discount (matched region + SKU pairs)",
    )
    fig.update_yaxes(tickformat=".0%")
    fig.update_layout(legend=dict(orientation="h", y=1.08), height=440)
    return fig


def fig_regional(latest: pd.DataFrame, model: str = "H100"):
    d = _ondemand_per_gpu(latest)
    d = d[d["gpu_model"] == model]
    if d.empty:
        return None
    d = d.sort_values("price_usd_per_gpu_hour")
    fig = px.strip(
        d, x="price_usd_per_gpu_hour", y="provider", color="provider",
        hover_data=["region", "sku"], color_discrete_map=COLORS,
        labels={"price_usd_per_gpu_hour": "USD / GPU-hour", "provider": ""},
        title=f"{model} on-demand price dispersion across regions (each dot = one region × SKU)",
    )
    fig.update_layout(showlegend=False, height=380)
    return fig


def fig_classes(class_latest: pd.DataFrame):
    """Like-for-like: cheapest full region for each reference machine, per GPU-hour, all in."""
    d = class_latest[class_latest["price_type"] == "ondemand"]
    if d.empty:
        return None
    floor = d.loc[d.groupby(["class_id", "provider"])["price_per_gpu"].idxmin()]
    order = [c.id for c in classes.CLASSES]
    label = {c.id: c.label for c in classes.CLASSES}
    floor = floor.assign(cls=floor["class_id"].map(label))
    fig = px.bar(
        floor, x="cls", y="price_per_gpu", color="provider", barmode="group",
        color_discrete_map=COLORS, custom_data=["machine", "region"],
        category_orders={"cls": [label[c] for c in order]},
        labels={"price_per_gpu": "USD / GPU-hour, all in (cheapest region)", "cls": "",
                "provider": ""},
        title="Like for like: the same class of machine at each cloud, host VM included",
    )
    fig.update_traces(hovertemplate="%{customdata[0]} in %{customdata[1]}<br>"
                                    "$%{y:,.2f} per GPU-hour<extra></extra>")
    fig.update_layout(legend=dict(orientation="h", y=1.08), height=480)
    return fig


def fig_index(history: pd.DataFrame):
    """Chained matched-item price index, against the naive median it replaces."""
    idx = insights.price_index(history)
    if idx.empty:
        return None
    idx = idx.assign(kind=idx["price_type"].map({"ondemand": "On-demand", "spot": "Spot"}))
    fig = px.line(
        idx, x="week_of", y="index", color="provider", facet_col="kind",
        color_discrete_map=COLORS, markers=True,
        custom_data=["matched", "changed", "naive_index"],
        labels={"index": "Price index (first week = 100)", "week_of": "", "provider": ""},
        title="Price index — same SKU, same region, week over week (chained, all accelerators)",
    )
    fig.update_traces(hovertemplate="%{x}: %{y:.1f}<br>%{customdata[0]:.0f} prices matched, "
                                    "%{customdata[1]:.0f} changed<br>naive median index "
                                    "%{customdata[2]:.1f}<extra></extra>")
    fig.update_layout(legend=dict(orientation="h", y=1.12), height=460)
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
    return fig


def kpi_cards(latest: pd.DataFrame, class_latest: pd.DataFrame) -> str:
    cards = []
    newest = latest["week_of"].max()
    annotated = regions.annotate(latest)
    h100 = class_latest[(class_latest["class_id"] == "8x-h100")
                        & (class_latest["price_type"] == "ondemand")]
    for provider in ("AWS", "Azure", "GCP"):
        d = annotated[annotated["provider"] == provider]
        if d.empty:
            continue
        node = h100[h100["provider"] == provider]
        floor = f"${node['price_per_gpu'].min():,.2f}" if not node.empty else "—"
        full = d.loc[d["region_type"] == regions.PRIMARY, "region"].nunique()
        edge = d.loc[d["region_type"] != regions.PRIMARY, "region"].nunique()
        week = d["week_of"].iloc[0]
        stale = (f"<p class='sub'>as of the week of {week}: this week's fetch has not "
                 f"succeeded yet</p>" if week < newest else "")
        cards.append(
            f"<div><h3 class='is-{provider.lower()}'>{provider}</h3>"
            f"<p class='big'>{floor}</p>"
            f"<p class='sub'>8x H100 node, per GPU-hour, host included</p>"
            f"<p class='sub'>{full} full regions"
            + (f" (+{edge} edge, extended or government zones)" if edge else "")
            + f" · {d['gpu_model'].nunique()} accelerator models</p>{stale}</div>")
    return "<div class='figures'>" + "".join(cards) + "</div>"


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


def build(history: pd.DataFrame) -> None:
    flagged = labels.implausible(history)
    n_excluded_all = int(flagged.sum())
    marked = latest_by_provider(weekly(history.assign(implausible=flagged)))
    n_excluded_latest = int(marked["implausible"].sum())
    history = weekly(history.loc[~flagged])
    latest = latest_by_provider(history)
    snapshot_date = history["week_of"].max()
    n_snapshots = history["week_of"].nunique()

    class_latest = insights.latest_primary(classes.class_prices(history, load_general()))
    at_par = insights.at_par_skus(latest)

    figs = [fig_map(latest), fig_continent(latest), fig_classes(class_latest),
            fig_latest_floor(latest), fig_spot_discount(latest)]
    regional = fig_regional(latest)
    if regional is not None:
        figs.append(regional)
    figs.append(fig_index(history))
    figs = [f for f in figs if f is not None]

    excluded = (f" {n_excluded_all} price points across the history are excluded as "
                "implausible (under 5% of the same week's median for that provider, GPU and "
                "price type); the raw snapshots keep them." if n_excluded_all else "")
    par_note = (" Azure lists Spot for " + ", ".join(at_par) + " at the full pay-as-you-go "
                "price in every region; that is no discount, so those listings are left out of "
                "the spot comparisons." if at_par else "")

    body = kpi_cards(latest, class_latest) + theme.render(figs) + f"""
<p class="caption"><b>How these prices are collected, and how they are compared.</b>
Azure comes from the public Retail Prices API (pay-as-you-go and Spot, Linux); AWS from the
Vantage mirror of the official Price List (on-demand and spot, Linux); Google Cloud from the
Cloud Billing Catalog API (on-demand and preemptible). AWS and Azure sell whole GPU VMs, while
Google bills the GPU and the host VM's vCPUs and RAM separately, so per-GPU SKU prices are not
like for like. The like-for-like chart prices one reference machine per provider complete:
instance price per GPU at AWS and Azure, and at Google the GPU plus the vCPU and RAM of the
matching machine type at that family's rates (Google's host rates are collected from
2026-12-23; earlier weeks reuse those rates, and Google did not change an on-demand GPU price in
the 29 weeks before). The cheapest-price-per-accelerator chart still divides each provider's own
SKUs, so Google's bars there leave the host out. Google's Dynamic Workload Scheduler (DWS)
prices, capacity you queue for or book for a fixed window, are tracked separately and kept out
of every on-demand comparison.{par_note} The price index compares each price with the same SKU
in the same region the week before, so a newly added region cannot move it; the old history
chart plotted the median of whatever was listed, which rose whenever dearer regions joined.
List prices only: negotiated and committed-use discounts are not reflected anywhere on this
page.{excluded} Regions are full commercial regions: AWS Local Zones and Wavelength Zones,
Azure edge and Extended Zones, and government clouds are in the dataset but not counted as
regions, and same-metro dots on the map are nudged apart so all three providers stay
visible.</p>
<p class="caption"><b>Corrections, November and December 2026.</b> Until the 2026-11-02 snapshot the
tracker counted Google's DWS prices as on-demand, which made Google look like the cheapest
cloud for H100, H200 and B200. Its real on-demand H100 floor on 2026-11-02 was $9.80 per
GPU-hour, not $4.20, against $6.88 at AWS and $6.98 at Azure: the most expensive of the three,
not the cheapest. Every snapshot on this page has been re-labelled from the SKU descriptions. AWS's
Trainium and Inferentia chips are missing from 2026-07-13 to 2026-11-02 because the upstream
dataset stopped counting them as accelerators; they are now counted from the instance family.
There is no snapshot for the week of 2026-10-05: the scheduled run never started. Azure is
missing for the weeks of 2026-11-30 and 2026-12-07: its price API rate-limited the run (HTTP 429)
and nothing retried. The tracker now waits out rate limits, and a daily run collects any
provider still missing for the week, so one failed fetch no longer costs a week. Until
2026-12-23 the region counts included 67 AWS edge zones, and the spot chart had no Google
bars because Google files spot prices under different SKU names.</p>"""

    html = theme.page(
        slug="index.html",
        title="AI Cloud GPU Pricing Tracker — AWS, Azure and Google Cloud",
        description=(f"GPU and accelerator list prices across AWS, Azure and Google Cloud, "
                     f"re-collected weekly. Latest: week of {snapshot_date}, "
                     f"{n_snapshots} weeks since collection began."),
        kicker="Live pricing",
        headline="What an hour of GPU costs, across three clouds",
        standfirst=("Re-collected every week from each provider's own pricing API, and kept "
                    "so the series grows. The interesting number is not today's floor but "
                    "which way it is moving."),
        byline=(f"Week of {snapshot_date} &middot; {n_snapshots} weekly "
                f"snapshot{'s' if n_snapshots != 1 else ''} collected"),
        body=body,
    )

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "index.html").write_text(html, encoding="utf-8")
    (DOCS_DIR / "LATEST.md").write_text(
        latest_md(latest, snapshot_date, n_excluded_latest, class_latest), encoding="utf-8")
    print(f"report built -> {DOCS_DIR / 'index.html'}")


if __name__ == "__main__":
    from common import consolidate
    build(consolidate())
