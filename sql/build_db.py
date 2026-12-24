"""Build cloud_market.db: a SQLite star schema over the project's datasets, cleaned by the same
functions as the published pages, so a query here and a number on the site agree
(tests/test_sql.py checks that they do).

Dimensions
  dim_provider               AWS, Azure, GCP
  dim_region                 every location in either price dataset, geo-enriched, with its
                             market and type: a full region; a local, wavelength, edge, extended
                             or government zone; or a code that is priced but not open to
                             customers. The pages compare full regions only.
  dim_gpu                    accelerator models, vendor-tagged
  dim_class                  the like-for-like machine classes (8x H100 node, 1x H100, ...)
Facts
  fact_gpu_price             every GPU price, one snapshot per provider and ISO week (week_of is
                             the Monday). Kept whole, with flags for what the pages leave out:
                             `excluded` with its `excluded_reason` (an implausible price, or
                             one for a machine the region does not have or no longer has) and
                             `spot_at_par` (Azure spot meters listed at the pay-as-you-go price).
  fact_class_price           the all-in price per GPU-hour of each class's machine per week,
                             region and price type, host VM included (Google: GPUs + vCPUs + RAM
                             + attached Local SSD)
  fact_general_price         VM, object storage and egress prices and Google's host vCPU, RAM and
                             Local SSD rates, with volume tiers
  fact_quarterly_financials  cloud revenue and operating income, every row sourced
  fact_market_share          Synergy / Canalys share estimates, every row sourced

Usage:  python sql/build_db.py      (writes data/cloud_market.db)
Query:  sql/analysis_queries.sql    (SQLite 3.35+, for ln and exp)
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "pricing_tracker"))
import classes  # noqa: E402
import labels  # noqa: E402
import regions  # noqa: E402
from common import audited, load_general  # noqa: E402

DB_PATH = REPO / "data" / "cloud_market.db"
PRICE_CSV = REPO / "data" / "gpu_price_history.csv"
MARKET_DIR = REPO / "data" / "market_history"

GPU_VENDOR = {
    "GB300": "NVIDIA", "GB200": "NVIDIA", "B300": "NVIDIA", "B200": "NVIDIA", "H200": "NVIDIA",
    "H100": "NVIDIA", "A100": "NVIDIA", "A100-80GB": "NVIDIA", "L40S": "NVIDIA",
    "L4": "NVIDIA", "A10": "NVIDIA", "A10G": "NVIDIA", "T4": "NVIDIA",
    "T4G": "NVIDIA", "V100": "NVIDIA", "P100": "NVIDIA", "P40": "NVIDIA",
    "P4": "NVIDIA", "K80": "NVIDIA", "K520": "NVIDIA", "M60": "NVIDIA",
    "RTX PRO 6000": "NVIDIA", "RTX PRO 4500": "NVIDIA", "Rubin": "NVIDIA",
    "MI300X": "AMD", "MI300A": "AMD", "MI25": "AMD", "V620": "AMD", "V520": "AMD",
    "V710": "AMD",
    "Gaudi": "Intel (Habana)", "Inferentia": "AWS", "Inferentia2": "AWS",
    "Trainium": "AWS", "Trainium2": "AWS", "Trainium3": "AWS", "Qualcomm AI 100": "Qualcomm",
}

DDL = """
DROP TABLE IF EXISTS fact_gpu_price;
DROP TABLE IF EXISTS fact_class_price;
DROP TABLE IF EXISTS fact_general_price;
DROP TABLE IF EXISTS fact_quarterly_financials;
DROP TABLE IF EXISTS fact_market_share;
DROP TABLE IF EXISTS dim_class;
DROP TABLE IF EXISTS dim_region;
DROP TABLE IF EXISTS dim_gpu;
DROP TABLE IF EXISTS dim_provider;

CREATE TABLE dim_provider (
    provider_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_region (
    region_id      INTEGER PRIMARY KEY,
    provider_id    INTEGER NOT NULL REFERENCES dim_provider(provider_id),
    region_code    TEXT NOT NULL,
    region_type    TEXT NOT NULL,    -- 'region' (a full region), the kind of zone, or
                                     -- 'unlisted' / 'preview': priced, but not open
    is_full_region INTEGER NOT NULL, -- 1 for the full commercial regions the pages compare
    market         TEXT,             -- the market a region competes in, e.g. 'US East'
    city           TEXT,
    country        TEXT,
    continent      TEXT,
    lat            REAL,
    lon            REAL,
    UNIQUE (provider_id, region_code)
);

CREATE TABLE dim_gpu (
    gpu_id INTEGER PRIMARY KEY,
    model  TEXT NOT NULL UNIQUE,
    vendor TEXT
);

CREATE TABLE dim_class (
    class_id  TEXT PRIMARY KEY,      -- e.g. '8x-h100'
    label     TEXT NOT NULL,         -- e.g. '8x H100 training node'
    gpu_model TEXT NOT NULL,
    gpus      INTEGER NOT NULL
);

CREATE TABLE fact_gpu_price (
    price_id               INTEGER PRIMARY KEY,
    week_of                TEXT NOT NULL,   -- Monday of the ISO week
    snapshot_date          TEXT NOT NULL,
    region_id              INTEGER NOT NULL REFERENCES dim_region(region_id),
    gpu_id                 INTEGER NOT NULL REFERENCES dim_gpu(gpu_id),
    sku                    TEXT NOT NULL,
    price_type             TEXT NOT NULL
                           CHECK (price_type IN ('ondemand','spot','reserved',
                                                 'dws_duration','dws_calendar')),
    gpu_count              REAL,
    price_usd_hour         REAL NOT NULL,
    price_usd_per_gpu_hour REAL,
    excluded               INTEGER NOT NULL,  -- 1: no comparison uses this price
    excluded_reason        TEXT,              -- 'implausible' (under 5% of the week's median),
                                              -- 'no machine listed' (priced in a region whose list
                                              -- of machines has none), 'retired' (Azure) or
                                              -- 'on no list' (no list covers the machine)
    spot_at_par            INTEGER NOT NULL   -- an Azure spot meter at the pay-as-you-go price
);
CREATE INDEX idx_price_week   ON fact_gpu_price(week_of);
CREATE INDEX idx_price_gpu    ON fact_gpu_price(gpu_id, price_type);
CREATE INDEX idx_price_item   ON fact_gpu_price(region_id, sku, price_type, week_of);

CREATE TABLE fact_class_price (
    week_of         TEXT NOT NULL,
    class_id        TEXT NOT NULL REFERENCES dim_class(class_id),
    region_id       INTEGER NOT NULL REFERENCES dim_region(region_id),
    price_type      TEXT NOT NULL CHECK (price_type IN ('ondemand','spot','reserved')),
    machine         TEXT NOT NULL,   -- instance type, VM size or machine type
    price_per_gpu   REAL NOT NULL,   -- USD per GPU-hour, host included: gpu_part + host_part
    gpu_part        REAL NOT NULL,
    host_part       REAL NOT NULL,   -- Google's vCPUs, RAM and attached Local SSD; 0 where the
                                     -- price includes them
    host_backfilled INTEGER NOT NULL, -- 1: a week before Google's host rates were first collected
    PRIMARY KEY (week_of, class_id, region_id, price_type)
);

CREATE TABLE fact_general_price (
    general_id INTEGER PRIMARY KEY,
    week_of    TEXT NOT NULL,
    region_id  INTEGER NOT NULL REFERENCES dim_region(region_id),
    product    TEXT NOT NULL
               CHECK (product IN ('vm','storage','egress','host_cpu','host_ram','host_ssd')),
    sku        TEXT NOT NULL,        -- VM size, storage class, or Google machine family
    price_type TEXT NOT NULL CHECK (price_type IN ('ondemand','spot')),
    unit       TEXT NOT NULL,        -- hour, gb_month, gb, vcpu_hour, gib_hour, gib_month
    tier_start REAL NOT NULL,        -- monthly volume where this price starts (storage, egress)
    price_usd  REAL NOT NULL
);
CREATE INDEX idx_general ON fact_general_price(product, region_id, week_of);

CREATE TABLE fact_quarterly_financials (
    quarter               TEXT NOT NULL,           -- e.g. 2024Q3 (calendar)
    provider_id           INTEGER NOT NULL REFERENCES dim_provider(provider_id),
    revenue_musd          REAL,
    operating_income_musd REAL,
    note                  TEXT,
    source_url            TEXT,
    PRIMARY KEY (quarter, provider_id)
);

CREATE TABLE fact_market_share (
    quarter          TEXT NOT NULL,
    firm             TEXT NOT NULL,                -- Synergy | Canalys
    provider_id      INTEGER NOT NULL REFERENCES dim_provider(provider_id),
    share_pct        REAL,
    market_size_busd REAL,
    source_url       TEXT,
    PRIMARY KEY (quarter, firm, provider_id)
);
"""


def _rows(df: pd.DataFrame, cols: list[str]):
    """Plain tuples for executemany, NaN as NULL."""
    d = df[cols].astype(object)
    return d.where(d.notna(), None).itertuples(index=False, name=None)


def gpu_prices(raw: pd.DataFrame) -> pd.DataFrame:
    """One snapshot per provider-week, every row kept, with the pages' exclusions as flags."""
    df = audited(raw).rename(columns={"excluded": "excluded_reason"})
    df["excluded"] = df["excluded_reason"].notna()
    kept = df[~df["excluded"]]
    df["spot_at_par"] = labels.spot_at_par(kept).reindex(df.index, fill_value=False)
    return df


def build(db_path: Path = DB_PATH) -> None:
    prices = gpu_prices(pd.read_csv(PRICE_CSV))
    general = load_general()
    clean = prices[~prices["excluded"]].drop(columns=["excluded", "excluded_reason",
                                                      "spot_at_par"])
    class_df = classes.class_prices(clean, general)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(DDL)

    providers = sorted(set(prices["provider"]) | set(general["provider"]))
    con.executemany("INSERT INTO dim_provider(name) VALUES (?)", [(p,) for p in providers])
    pid = {name: i for i, name in con.execute("SELECT provider_id, name FROM dim_provider")}

    places = pd.concat([prices[["provider", "region"]], general[["provider", "region"]]])
    places = regions.annotate(places.drop_duplicates())
    places["provider_id"] = places["provider"].map(pid)
    places["is_full_region"] = (places["region_type"] == regions.PRIMARY).astype(int)
    con.executemany(
        "INSERT INTO dim_region(provider_id, region_code, region_type, is_full_region, market,"
        " city, country, continent, lat, lon) VALUES (?,?,?,?,?,?,?,?,?,?)",
        _rows(places, ["provider_id", "region", "region_type", "is_full_region", "market",
                       "city", "country", "continent", "lat", "lon"]))
    rid = {(prov, code): i for i, prov, code in con.execute(
        "SELECT region_id, p.name, region_code FROM dim_region r"
        " JOIN dim_provider p USING (provider_id)")}

    gpus = sorted(prices["gpu_model"].unique())
    con.executemany("INSERT INTO dim_gpu(model, vendor) VALUES (?,?)",
                    [(g, GPU_VENDOR.get(g, "unknown")) for g in gpus])
    gid = {model: i for i, model in con.execute("SELECT gpu_id, model FROM dim_gpu")}

    con.executemany("INSERT INTO dim_class VALUES (?,?,?,?)",
                    [(c.id, c.label, c.model, next(iter(c.machines.values())).gpus)
                     for c in classes.CLASSES])

    prices["region_id"] = [rid[k] for k in zip(prices["provider"], prices["region"])]
    prices["gpu_id"] = prices["gpu_model"].map(gid)
    prices[["excluded", "spot_at_par"]] = prices[["excluded", "spot_at_par"]].astype(int)
    con.executemany(
        "INSERT INTO fact_gpu_price(week_of, snapshot_date, region_id, gpu_id, sku, price_type,"
        " gpu_count, price_usd_hour, price_usd_per_gpu_hour, excluded, excluded_reason,"
        " spot_at_par) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        _rows(prices, ["week_of", "snapshot_date", "region_id", "gpu_id", "sku", "price_type",
                       "gpu_count", "price_usd_hour", "price_usd_per_gpu_hour", "excluded",
                       "excluded_reason", "spot_at_par"]))

    class_df["region_id"] = [rid[k] for k in zip(class_df["provider"], class_df["region"])]
    class_df["host_backfilled"] = class_df["host_backfilled"].astype(int)
    con.executemany(
        "INSERT INTO fact_class_price VALUES (?,?,?,?,?,?,?,?,?)",
        _rows(class_df, ["week_of", "class_id", "region_id", "price_type", "machine",
                         "price_per_gpu", "gpu_part", "host_part", "host_backfilled"]))

    if not general.empty:
        general = general.assign(
            region_id=[rid[k] for k in zip(general["provider"], general["region"])])
        con.executemany(
            "INSERT INTO fact_general_price(week_of, region_id, product, sku, price_type, unit,"
            " tier_start, price_usd) VALUES (?,?,?,?,?,?,?,?)",
            _rows(general, ["week_of", "region_id", "product", "sku", "price_type", "unit",
                            "tier_start", "price_usd"]))

    fin_csv = MARKET_DIR / "quarterly_financials.csv"
    if fin_csv.exists():
        fin = pd.read_csv(fin_csv)
        fin["provider_id"] = fin["provider"].map(pid)
        con.executemany(
            "INSERT OR REPLACE INTO fact_quarterly_financials VALUES (?,?,?,?,?,?)",
            _rows(fin, ["quarter", "provider_id", "revenue_musd", "operating_income_musd",
                        "note", "source_url"]))

    share_csv = MARKET_DIR / "market_share.csv"
    if share_csv.exists():
        share = pd.read_csv(share_csv)
        share["provider_id"] = share["provider"].map(pid)
        con.executemany(
            "INSERT OR REPLACE INTO fact_market_share VALUES (?,?,?,?,?,?)",
            _rows(share, ["quarter", "firm", "provider_id", "share_pct", "market_size_busd",
                          "source_url"]))

    con.commit()
    for table in ("dim_provider", "dim_region", "dim_gpu", "dim_class", "fact_gpu_price",
                  "fact_class_price", "fact_general_price", "fact_quarterly_financials",
                  "fact_market_share"):
        n = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table}: {n:,} rows")
    con.close()
    print(f"\ndatabase -> {db_path}")


if __name__ == "__main__":
    build()
