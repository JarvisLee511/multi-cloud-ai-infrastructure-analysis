"""Which datasets still need a snapshot this week.

Prices are point-in-time: a week that is not collected can never be collected later. The
workflow therefore runs every day and asks this module what is missing for the current ISO
week (Monday to Sunday, UTC). Monday's run normally collects everything; if a provider
fails (Azure answered HTTP 429 on 2026-12-01 and 2026-12-08 and both weeks were lost), the
next day's run collects just that provider, and so on until Sunday.

Standard library only, so the workflow can call it before installing any packages:

    python3 pricing_tracker/collection_plan.py            # datasets missing this week
    python3 pricing_tracker/collection_plan.py all        # every dataset (a forced re-collection)
    python3 pricing_tracker/collection_plan.py azure,gcp  # exactly these
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# dataset -> folder holding its snapshot files, named YYYY-MM-DD_<dataset>.csv
DATASETS: dict[str, Path] = {
    "aws": REPO_ROOT / "data" / "pricing_history",
    "azure": REPO_ROOT / "data" / "pricing_history",
    "gcp": REPO_ROOT / "data" / "pricing_history",
    # which regions have which GPU machine (fetch_machines.py)
    "aws-machines": REPO_ROOT / "data" / "machine_history",
    "azure-machines": REPO_ROOT / "data" / "machine_history",
    "gcp-machines": REPO_ROOT / "data" / "machine_history",
    # VMs, object storage, egress and Google's host rates (fetch_general.py)
    "aws-general": REPO_ROOT / "data" / "general_history",
    "azure-general": REPO_ROOT / "data" / "general_history",
    "gcp-general": REPO_ROOT / "data" / "general_history",
}


def week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def last_collected(dataset: str, datasets: dict[str, Path] | None = None) -> dt.date | None:
    folder = (datasets or DATASETS)[dataset]
    dates = []
    for path in folder.glob(f"*_{dataset}.csv"):
        try:
            dates.append(dt.date.fromisoformat(path.name[:10]))
        except ValueError:
            continue
    return max(dates) if dates else None


def missing(today: dt.date | None = None, datasets: dict[str, Path] | None = None) -> list[str]:
    """Datasets with no snapshot on or after this week's Monday."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    monday = week_start(today)
    out = []
    for name in (datasets or DATASETS):
        last = last_collected(name, datasets)
        if last is None or last < monday:
            out.append(name)
    return out


def resolve(request: str = "missing", today: dt.date | None = None,
            datasets: dict[str, Path] | None = None) -> list[str]:
    """Turn 'missing', 'all' or 'aws,azure' into a list of dataset names."""
    names = list(datasets or DATASETS)
    request = (request or "missing").strip().lower()
    if request == "missing":
        return missing(today, datasets)
    if request == "all":
        return names
    wanted = [p for p in request.replace(",", " ").split() if p]
    unknown = [p for p in wanted if p not in names]
    if unknown:
        raise SystemExit(f"unknown dataset(s): {', '.join(unknown)} (known: {', '.join(names)})")
    return wanted


if __name__ == "__main__":
    print(" ".join(resolve(sys.argv[1] if len(sys.argv) > 1 else "missing")))
