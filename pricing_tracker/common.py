"""Shared schema and helpers for the GPU pricing tracker.

Every fetcher returns a pandas DataFrame with the columns in SCHEMA, one row
per (region, SKU, price_type). Prices are USD per hour. price_usd_per_gpu_hour
is filled only when the GPU count for the SKU is known.

Snapshots are files named by the UTC day they were collected. Reports work in weeks:
`week_of` is the Monday of the collection day's ISO week, and each provider contributes
one snapshot per week (see `weekly`). That keeps the series evenly spaced when GitHub
starts a scheduled run hours late, and lets a provider that failed on Monday be collected
later in the same week without displacing the others.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import random
import sys
import time
from pathlib import Path

import pandas as pd
import requests

import labels

REPO_ROOT = Path(__file__).resolve().parents[1]
HISTORY_DIR = REPO_ROOT / "data" / "pricing_history"
CONSOLIDATED_CSV = REPO_ROOT / "data" / "gpu_price_history.csv"
GENERAL_DIR = REPO_ROOT / "data" / "general_history"
GENERAL_CSV = REPO_ROOT / "data" / "general_price_history.csv"
DOCS_DIR = REPO_ROOT / "docs"

SCHEMA = [
    "snapshot_date",   # YYYY-MM-DD (UTC) the prices were collected
    "provider",        # AWS | Azure | GCP
    "region",          # provider-native region code
    "sku",             # instance type / ARM SKU / billing SKU description
    "gpu_model",       # normalized accelerator model (H100, A100, T4, ...)
    "gpu_count",       # GPUs per instance (float; fractional for partial GPUs)
    "price_type",      # ondemand | spot | dws_duration | dws_calendar (see labels.py)
    "price_usd_hour",  # instance price per hour, USD
    "price_usd_per_gpu_hour",  # price_usd_hour / gpu_count when known
    "source",          # data source identifier
]

# General cloud prices (fetch_general.py): VMs, object storage, egress, Google host rates.
GENERAL_SCHEMA = [
    "snapshot_date",   # YYYY-MM-DD (UTC) the prices were collected
    "provider",        # AWS | Azure | GCP
    "region",          # provider-native region code
    "product",         # vm | host_cpu | host_ram | storage | egress
    "sku",             # m6i.xlarge, Standard_D4s_v5, a Google family (A3, N2), S3 Standard, ...
    "price_type",      # ondemand | spot
    "unit",            # hour | vcpu_hour | gib_hour | gb_month | gb
    "tier_start",      # volume (GB or GB-month) where this price starts; 0 when untiered
    "price_usd",       # USD per unit
    "source",
]

# --------------------------------------------------------------------------- HTTP

RETRY_STATUS = {429, 500, 502, 503, 504}


def _retry_after(resp: requests.Response) -> float | None:
    """Seconds the server asked us to wait: the standard Retry-After header or a vendor
    variant such as Azure's x-ms-ratelimit-retailPrices-retry-after."""
    for name, value in resp.headers.items():
        if not name.lower().endswith("retry-after"):
            continue
        try:
            return max(0.0, float(value))
        except ValueError:
            pass
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        return max(0.0, (when - dt.datetime.now(dt.timezone.utc)).total_seconds())
    return None


def http_get(url: str, *, params=None, headers=None, timeout: float = 120,
             attempts: int = 6, label: str = "", sleep=time.sleep) -> requests.Response:
    """GET with retries for rate limits (429), server errors and dropped connections.

    Waits as long as the server asks (Retry-After) or backs off exponentially, so a
    throttled API costs a few minutes instead of a week of data."""
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as exc:
            if attempt == attempts:
                raise
            wait = min(2 ** attempt, 60) + random.uniform(0, 1)
            print(f"[{label}] {type(exc).__name__}; retry {attempt}/{attempts - 1} "
                  f"in {wait:.0f}s", file=sys.stderr)
            sleep(wait)
            continue
        if resp.status_code not in RETRY_STATUS or attempt == attempts:
            resp.raise_for_status()
            return resp
        asked = _retry_after(resp)
        wait = (asked + 1) if asked is not None else min(2 ** attempt * 5, 120)
        wait += random.uniform(0, 2)
        print(f"[{label}] HTTP {resp.status_code}; retry {attempt}/{attempts - 1} "
              f"in {wait:.0f}s", file=sys.stderr)
        sleep(wait)
    raise RuntimeError("unreachable")


# --------------------------------------------------------------------------- snapshots


def today_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def week_of(date: str | dt.date) -> str:
    """Monday (ISO week start) of a YYYY-MM-DD date, as YYYY-MM-DD."""
    day = dt.date.fromisoformat(str(date)[:10])
    return (day - dt.timedelta(days=day.weekday())).isoformat()


def finalize(rows: list[dict], provider: str, source: str) -> pd.DataFrame:
    """Build a schema-conformant DataFrame from raw row dicts."""
    df = pd.DataFrame(rows)
    df["snapshot_date"] = today_utc()
    df["provider"] = provider
    df["source"] = source
    df["price_usd_hour"] = pd.to_numeric(df["price_usd_hour"], errors="coerce")
    df = df[df["price_usd_hour"] > 0]
    df["gpu_count"] = pd.to_numeric(df.get("gpu_count"), errors="coerce")
    df["price_usd_per_gpu_hour"] = df["price_usd_hour"] / df["gpu_count"]
    df = df.reindex(columns=SCHEMA)
    df = df.drop_duplicates(subset=["region", "sku", "price_type"], keep="first")
    return df.sort_values(["region", "sku", "price_type"]).reset_index(drop=True)


def save_snapshot(df: pd.DataFrame, provider: str) -> Path:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    path = HISTORY_DIR / f"{today_utc()}_{provider.lower()}.csv"
    df.to_csv(path, index=False)
    return path


def consolidate() -> pd.DataFrame:
    """Rebuild the consolidated long table from all snapshot files.

    Snapshots stay exactly as collected; labels (price type, model, GPU count) are
    re-derived from the SKU text on every rebuild, so a labelling fix reaches the whole
    history (see labels.py)."""
    files = sorted(HISTORY_DIR.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no snapshots in {HISTORY_DIR}")
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df = labels.normalise(df)
    df = df.drop_duplicates(
        subset=["snapshot_date", "provider", "region", "sku", "price_type"]
    )
    CONSOLIDATED_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(CONSOLIDATED_CSV, index=False)
    return df


def weekly(history: pd.DataFrame) -> pd.DataFrame:
    """One snapshot per provider per ISO week, with a `week_of` column.

    When a provider was collected twice in one week (a manual re-run, or 2026-07-27 and
    2026-07-30), the first collection of the week is kept, the one nearest the schedule."""
    df = history.copy()
    df["week_of"] = df["snapshot_date"].map(week_of)
    first = df.groupby(["provider", "week_of"])["snapshot_date"].transform("min")
    return df.loc[df["snapshot_date"] == first].reset_index(drop=True)


def latest(history: pd.DataFrame) -> pd.DataFrame:
    """Each provider's most recent weekly snapshot.

    Normally all three share the latest week. If one provider's fetch failed all week, its
    previous week stands in (its rows keep their own `week_of`, so a page can say so)
    instead of the provider vanishing from every chart, as Azure did on 2026-12-01."""
    wk = history if "week_of" in history else weekly(history)
    last = wk.groupby("provider")["week_of"].transform("max")
    return wk.loc[wk["week_of"] == last].reset_index(drop=True)


def load_history() -> pd.DataFrame:
    """The consolidated history, one snapshot per provider-week, minus prices that fail the
    plausibility check."""
    return weekly(labels.plausible(pd.read_csv(CONSOLIDATED_CSV)))


# --------------------------------------------------------------------------- general prices


def finalize_general(rows: list[dict], provider: str, source: str) -> pd.DataFrame:
    """Schema-conformant general-price rows. A zero price is kept only for egress, where a
    free first tier is a real price; anywhere else it is a missing one."""
    df = pd.DataFrame(rows, columns=[c for c in GENERAL_SCHEMA
                                     if c not in ("snapshot_date", "provider", "source")])
    df["snapshot_date"] = today_utc()
    df["provider"] = provider
    df["source"] = source
    df["price_usd"] = pd.to_numeric(df["price_usd"], errors="coerce")
    df["tier_start"] = pd.to_numeric(df["tier_start"], errors="coerce").fillna(0)
    ok = (df["price_usd"] > 0) | ((df["product"] == "egress") & (df["price_usd"] == 0))
    df = df.loc[ok].reindex(columns=GENERAL_SCHEMA)
    df = df.drop_duplicates(subset=["region", "product", "sku", "price_type", "tier_start"])
    return df.sort_values(["product", "region", "sku", "price_type", "tier_start"]
                          ).reset_index(drop=True)


def save_general(df: pd.DataFrame, provider: str) -> Path:
    GENERAL_DIR.mkdir(parents=True, exist_ok=True)
    path = GENERAL_DIR / f"{today_utc()}_{provider.lower()}-general.csv"
    df.to_csv(path, index=False)
    return path


def consolidate_general() -> pd.DataFrame | None:
    """Rebuild data/general_price_history.csv from the snapshots (None before the first)."""
    files = sorted(GENERAL_DIR.glob("*-general.csv"))
    if not files:
        return None
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df = df.drop_duplicates(
        subset=["snapshot_date", "provider", "region", "product", "sku", "price_type",
                "tier_start"])
    df.to_csv(GENERAL_CSV, index=False)
    return df


def load_general() -> pd.DataFrame:
    """General prices, one snapshot per provider-week (empty before the first collection)."""
    if not GENERAL_CSV.exists():
        return pd.DataFrame(columns=GENERAL_SCHEMA + ["week_of"])
    return weekly(pd.read_csv(GENERAL_CSV))
