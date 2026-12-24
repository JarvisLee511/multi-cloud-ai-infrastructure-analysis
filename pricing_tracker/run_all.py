"""Weekly tracker entry point: fetch, consolidate, rebuild every page, validate.

    python run_all.py                      # datasets this week is still missing (the default)
    python run_all.py --datasets all       # re-collect everything
    python run_all.py --datasets azure     # one provider

A provider failure is logged but does not abort the run: the snapshot is taken with
whatever succeeded, the pages are rebuilt, and validation turns the CI run red. The next
day's scheduled run collects whatever is still missing for the week (collection_plan.py).
"""
from __future__ import annotations

import argparse
import sys
import traceback

import pandas as pd

import build_report
import collection_plan
import fetch_aws
import fetch_azure
import fetch_gcp
import fetch_general
import fetch_machines
import labels
import regions
from common import (audited, consolidate, consolidate_general, load_machines, save_general,
                    save_machines, save_snapshot, warn, weekly)

# dataset -> (fetch function, provider, saver)
FETCHERS = {
    "aws": (fetch_aws.fetch, "AWS", save_snapshot),
    "azure": (fetch_azure.fetch, "Azure", save_snapshot),
    "gcp": (fetch_gcp.fetch, "GCP", save_snapshot),
    "aws-machines": (fetch_machines.fetch_aws, "AWS", save_machines),
    "azure-machines": (fetch_machines.fetch_azure, "Azure", save_machines),
    "gcp-machines": (fetch_machines.fetch_gcp, "GCP", save_machines),
    "aws-general": (fetch_general.fetch_aws_general, "AWS", save_general),
    "azure-general": (fetch_general.fetch_azure_general, "Azure", save_general),
    "gcp-general": (fetch_general.fetch_gcp_general, "GCP", save_general),
}

# Data-validation gates: if any fails, the run exits non-zero so the CI run
# turns red and we notice — instead of silently committing thin/broken data.
# The label, count and machine-list gates each exist because the data went wrong
# that way once without any gate noticing (see labels.py for the details).
MIN_ROWS = {"AWS": 800, "Azure": 800, "GCP": 300}
H100_SANE_RANGE = (1.0, 50.0)  # USD per GPU-hour, cheapest on-demand
VANISH_MIN_ROWS = 10  # a model this common last week should not disappear silently


def validate(history: pd.DataFrame) -> list[str]:
    """Checks on the latest week (one snapshot per provider, see common.weekly)."""
    wk = weekly(history)
    weeks = sorted(wk["week_of"].unique())
    latest = wk[wk["week_of"] == weeks[-1]]
    problems = []
    for provider, minimum in MIN_ROWS.items():
        n = len(latest[latest["provider"] == provider])
        if n < minimum:
            problems.append(f"{provider}: {n} rows in the week of {weeks[-1]} "
                            f"(expected >= {minimum})")
    h100 = latest[(latest["gpu_model"] == "H100")
                  & (latest["price_type"] == "ondemand")
                  & latest["price_usd_per_gpu_hour"].notna()]
    if h100.empty:
        problems.append("no H100 on-demand prices in latest snapshot")
    else:
        floor = h100["price_usd_per_gpu_hour"].min()
        if not (H100_SANE_RANGE[0] < floor < H100_SANE_RANGE[1]):
            problems.append(f"cheapest H100 ${floor:,.2f}/GPU-hr is outside sane range")
    if (latest["price_usd_hour"] <= 0).any():
        problems.append("non-positive prices present")

    # A discounted or preemptible Google SKU counted as on-demand (the DWS bug).
    gcp_od = latest[(latest["provider"] == "GCP") & (latest["price_type"] == "ondemand")]
    mislabelled = gcp_od[gcp_od["sku"].str.contains("DWS|Spot", regex=True)]
    if len(mislabelled):
        problems.append(f"GCP: {len(mislabelled)} DWS/Spot SKUs labelled on-demand")
    # A Google machine that has no on-demand sale shown as an on-demand offer.
    unsold = gcp_od[gcp_od["sku"].map(
        lambda s: labels.gcp_price_type(s, "OnDemand") == "reserved")]
    if len(unsold):
        problems.append(f"GCP: {len(unsold)} reservation-only SKUs labelled on-demand")

    # A frontier GPU with no GPU count has no per-GPU price and silently leaves the floors.
    uncounted = latest[(latest["provider"] == "Azure")
                       & latest["gpu_model"].isin(labels.FRONTIER_MODELS)
                       & latest["gpu_count"].isna()]
    if len(uncounted):
        problems.append("Azure: no GPU count for " + ", ".join(sorted(uncounted["sku"].unique())))

    # A model that was common last week and is gone now (Trainium/Inferentia, 2026-07-13).
    # Only judged for providers collected in both weeks: a provider missing from the latest
    # week has already failed the row-count gate above.
    if len(weeks) >= 2:
        prev = wk[wk["week_of"] == weeks[-2]]
        present = set(latest["provider"])
        before = prev[prev["provider"].isin(present)].groupby(["provider", "gpu_model"]).size()
        now = latest.groupby(["provider", "gpu_model"]).size()
        gone = [f"{p} {m}" for (p, m), n in before.items()
                if n >= VANISH_MIN_ROWS and (p, m) not in now.index]
        if gone:
            problems.append("models gone since last week: " + ", ".join(gone))
    return problems


# The lists that say which regions have which machine (fetch_machines.py) decide which prices
# count, so they have to be recent and still use the price lists' names for regions and machines.
# One source has gone 26 days without a rebuild (Google's, 2026-07-15 to 2026-08-10).
MACHINE_LIST_MAX_DAYS = 45
MIN_H100_REGIONS = 10  # AWS has it in 17, Azure in 28 and Google in 20 (2026-12-21)


def validate_machines(everything: pd.DataFrame, machines: pd.DataFrame) -> list[str]:
    """Checks on the machine lists behind each provider's latest prices. `everything` is
    common.audited(history)."""
    problems = []
    for provider, prices in everything.groupby("provider"):
        lists = machines[machines["provider"] == provider]
        if lists.empty:
            problems.append(f"{provider}: no list of machines by region")
            continue
        prices = prices[prices["week_of"] == prices["week_of"].max()]
        newest = lists[lists["week_of"] == lists["week_of"].max()]
        built = newest["list_date"].fillna(newest["snapshot_date"]).min()
        days = (pd.Timestamp(prices["snapshot_date"].max()) - pd.Timestamp(built)).days
        if days > MACHINE_LIST_MAX_DAYS:
            problems.append(f"{provider}: the list of machines by region was last rebuilt on "
                            f"{built}, {days} days before the latest prices")
        n = prices.loc[(prices["gpu_model"] == "H100") & (prices["price_type"] == "ondemand")
                       & prices["excluded"].isna(), "region"].nunique()
        if n < MIN_H100_REGIONS:
            problems.append(f"{provider}: only {n} regions have both an H100 price and an H100 "
                            f"machine (expected >= {MIN_H100_REGIONS})")
    return problems


def unmatched_machines(history: pd.DataFrame, machines: pd.DataFrame) -> list[str]:
    """Names one side has and the other does not. A price whose machine no list knows is left out
    of every comparison, so a new GPU would go missing without a word."""
    out = []
    priced = {p: set(x["sku"]) for p, x in history.groupby("provider")}
    google = sorted(s for s in priced.get("GCP", ()) if not labels.gcp_machines(s))
    if google:
        out.append(f"{len(google)} Google GPU SKU(s) that no known machine carries, left out of "
                   "every comparison until labels.GCP_MACHINES names it: " + "; ".join(google[:5]))
    for provider, withdrawn in (("GCP", labels.GCP_WITHDRAWN), ("AWS", labels.AWS_WITHDRAWN)):
        lists = machines[machines["provider"] == provider]
        listed = set(lists.loc[lists["week_of"] == lists["week_of"].max(), "machine"])
        carriers = {labels.machine_names(provider, s) for s in priced.get(provider, ())
                    if not labels.on_no_list(provider, s)}
        absent = sorted(c[0] for c in carriers if c and not set(c) & (listed | withdrawn))
        if absent and listed:
            out.append(f"{len(absent)} {provider} machine(s) priced but on no list, left out of "
                       "every comparison: " + ", ".join(absent))
        if found := sorted(listed & labels.GCP_UNLISTED):
            out.append("now on the list of Google's machines, so take it off labels.GCP_UNLISTED "
                       "and date it in insights.COUNTED_FROM: " + ", ".join(found))
    sizes = sorted(s for s in priced.get("Azure", ()) if labels.azure_series(s) is None
                   and not labels.AZURE_WITHDRAWN.search(s) and not labels.on_no_list("Azure", s))
    if sizes:
        out.append(f"{len(sizes)} Azure GPU size(s) with no series, left out of every comparison "
                   "until labels.AZURE_SERIES names it: " + "; ".join(sizes[:5]))
    azure = machines[machines["provider"] == "Azure"]
    table = set(azure.loc[azure["week_of"] == azure["week_of"].max(), "machine"])
    new = sorted(table - {series for _, series in labels.AZURE_SERIES} - {"NP-series"})  # an FPGA
    if new:
        out.append(f"{len(new)} GPU series in Microsoft's table that labels.AZURE_SERIES does not "
                   "name: " + "; ".join(new[:5]))
    return out


# General prices: every provider should price each product in at least this many regions.
GENERAL_MIN_REGIONS = {
    "AWS": {"vm": 20, "storage": 20, "egress": 20},
    "Azure": {"vm": 40, "storage": 40, "egress": 40},
    "GCP": {"host_cpu": 30, "host_ram": 30, "host_ssd": 30, "storage": 30, "egress": 25},
}


def validate_general(general: pd.DataFrame | None) -> list[str]:
    """Checks on each provider's latest general-price snapshot."""
    if general is None or general.empty:
        return []
    wk = weekly(general)
    problems = []
    for provider, products in GENERAL_MIN_REGIONS.items():
        d = wk[wk["provider"] == provider]
        if d.empty:
            continue  # not collected yet; the planner will fetch it
        d = d[d["week_of"] == d["week_of"].max()]
        for product, minimum in products.items():
            n = d.loc[d["product"] == product, "region"].nunique()
            if n < minimum:
                problems.append(f"{provider} general: {product} priced in {n} regions "
                                f"(expected >= {minimum})")
    return problems


def warnings(history: pd.DataFrame, general: pd.DataFrame | None = None,
             machines: pd.DataFrame | None = None) -> list[str]:
    """Worth a look but not a red run."""
    wk = weekly(history)
    latest_week = wk["week_of"].max()
    latest = wk[wk["week_of"] == latest_week]
    flagged = latest[labels.implausible(latest)]
    out = [f"implausible price excluded: {r.provider} {r.sku} {r.region} "
           f"${r.price_usd_per_gpu_hour:,.4f}/GPU-hr ({r.price_type})"
           for r in flagged.itertuples()]
    out += unmatched_machines(latest, load_machines() if machines is None else machines)
    seen = latest[["provider", "region"]]
    if general is not None and not general.empty:
        seen = pd.concat([seen, general[["provider", "region"]]])
    missing = regions.unmapped(seen)
    if missing:
        out.append(f"{len(missing)} full region(s) missing from region_geo.csv: "
                   + ", ".join(missing))
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--datasets", default="missing",
                        help="'missing' (default), 'all', or names such as 'aws,azure'")
    args = parser.parse_args(argv)
    todo = [d for d in collection_plan.resolve(args.datasets) if d in FETCHERS]
    if not todo:
        print("every dataset already has this week's snapshot; nothing to do")
        return

    succeeded = []
    for name in todo:
        fetch, provider, save = FETCHERS[name]
        try:
            df = fetch()
            path = save(df, provider)
            print(f"[{name}] {len(df):,} rows, {df['region'].nunique()} regions -> {path.name}")
            succeeded.append(name)
        except Exception:
            traceback.print_exc()
            warn(f"{name}: this fetch failed (see the log); the next daily run tries it again")

    if not succeeded:
        print("every fetch failed this run; pages left as they were", file=sys.stderr)
        sys.exit(1)

    history = consolidate()
    general = consolidate_general()
    print(f"history: {len(history):,} rows, {history['snapshot_date'].nunique()} snapshot date(s)")
    everything = audited(history)
    build_report.build(history, everything)

    for module_name in ("build_market_report", "build_regional_report",
                        "build_analysis_report", "build_outlook"):
        try:
            __import__(module_name).build()
        except FileNotFoundError as exc:
            print(f"{module_name} skipped (missing data): {exc}", file=sys.stderr)

    for w in warnings(history, general):
        warn(w)
    problems = (validate(history) + validate_machines(everything, load_machines())
                + validate_general(general))
    if problems:
        for p in problems:
            print(f"VALIDATION FAILED: {p}", file=sys.stderr)
        sys.exit(1)  # reports are built & committed (workflow commits on always())
    print("validation passed")


if __name__ == "__main__":
    main()
