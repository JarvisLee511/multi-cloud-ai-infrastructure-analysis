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
import labels
from common import REPO_ROOT, consolidate, save_snapshot, weekly

FETCHERS = {"aws": (fetch_aws, "AWS"), "azure": (fetch_azure, "Azure"), "gcp": (fetch_gcp, "GCP")}
REGION_GEO_CSV = REPO_ROOT / "pricing_tracker" / "region_geo.csv"

# Data-validation gates: if any fails, the run exits non-zero so the CI run
# turns red and we notice — instead of silently committing thin/broken data.
# The last three gates each exist because the data went wrong that way once
# without any gate noticing (see labels.py for the details).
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


def unmapped_regions(latest: pd.DataFrame, geo: pd.DataFrame) -> list[str]:
    """Regions selling GPUs that region_geo.csv does not know (new regions launch every few
    months; twelve had piled up unmapped by 2026-12)."""
    known = set(zip(geo["provider"], geo["region"]))
    seen = latest[["provider", "region"]].drop_duplicates()
    return sorted(f"{p} {r}" for p, r in zip(seen["provider"], seen["region"])
                  if (p, r) not in known)


def warnings(history: pd.DataFrame) -> list[str]:
    """Worth a look but not a red run."""
    wk = weekly(history)
    latest_week = wk["week_of"].max()
    latest = wk[wk["week_of"] == latest_week]
    flagged = latest[labels.implausible(latest)]
    out = [f"implausible price excluded: {r.provider} {r.sku} {r.region} "
           f"${r.price_usd_per_gpu_hour:,.4f}/GPU-hr ({r.price_type})"
           for r in flagged.itertuples()]
    if REGION_GEO_CSV.exists():
        regions = unmapped_regions(latest, pd.read_csv(REGION_GEO_CSV))
        if regions:
            out.append(f"{len(regions)} region(s) missing from region_geo.csv: "
                       + ", ".join(regions))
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
        module, provider = FETCHERS[name]
        try:
            df = module.fetch()
            path = save_snapshot(df, provider)
            print(f"[{provider}] {len(df):,} rows, {df['region'].nunique()} regions -> {path.name}")
            succeeded.append(provider)
        except Exception:
            traceback.print_exc()
            print(f"[{provider}] FAILED - continuing with remaining providers", file=sys.stderr)

    if not succeeded:
        print("every fetch failed this run; pages left as they were", file=sys.stderr)
        sys.exit(1)

    history = consolidate()
    print(f"history: {len(history):,} rows, {history['snapshot_date'].nunique()} snapshot date(s)")
    build_report.build(history)

    for module_name in ("build_market_report", "build_regional_report",
                        "build_analysis_report", "build_outlook"):
        try:
            __import__(module_name).build()
        except FileNotFoundError as exc:
            print(f"{module_name} skipped (missing data): {exc}", file=sys.stderr)

    for w in warnings(history):
        print(f"WARNING: {w}", file=sys.stderr)
    problems = validate(history)
    if problems:
        for p in problems:
            print(f"VALIDATION FAILED: {p}", file=sys.stderr)
        sys.exit(1)  # reports are built & committed (workflow commits on always())
    print("validation passed")


if __name__ == "__main__":
    main()
