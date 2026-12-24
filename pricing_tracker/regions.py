"""Where a cloud region is, which market it competes in, and whether it is a full region.

region_geo.csv holds one row per full region the tracker has seen, plus government regions,
Azure's few edge and extended zones, and the codes that are only priced: a billing catalog can
carry a region its provider does not list (`unlisted`: Google's asia-southeast4, Azure's
eastus3) or lists as coming soon (`preview`). AWS Local Zones and Wavelength Zones are
recognised from the zone code itself (`aws_zone_type`), so a new AWS zone never needs a row to
be kept out of region comparisons.

Why this matters: until 2026-12 the pages counted "97 AWS regions", 67 of which were AWS edge
zones (a few city blocks of capacity hanging off a parent region), against Azure and Google
counts that had almost none. Comparisons now use `primary()`: full commercial regions only,
the ones a customer can pick from the provider's own public list.

`market` is where a buyer would shop: the country, except that the United States is split into
US East, US Central and US West, because the three providers name and place their US regions
differently and a single "United States" row would hide that.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

GEO_CSV = Path(__file__).resolve().parent / "region_geo.csv"
GEO_COLUMNS = ["city", "country", "continent", "lat", "lon", "market", "region_type"]

PRIMARY = "region"
REGION_TYPES = (PRIMARY, "government", "local zone", "wavelength zone", "extended zone",
                "edge zone", "sovereign", "unlisted", "preview")

# AWS zone codes: us-east-1-bos-1 (Local Zone), ap-southeast-1-sggov-sin-1 (Local Zone),
# us-east-1-wl1-atl1 and us-east-1-wl1 (Wavelength). Checked against AWS's own
# locations.json on 2026-12-23: the only disagreement was us-east-2-mci-1, which that file
# calls a region although it is plainly a Kansas City zone.
_AWS_WAVELENGTH = re.compile(r"-wl\d+(-|$)")
_AWS_LOCAL_ZONE = re.compile(r"^[a-z]{2}(-gov)?-[a-z]+-\d+-([a-z]+-)?[a-z]{3}-\d+[a-z]?$")


def aws_zone_type(code: str) -> str:
    """Region type of an AWS location code."""
    code = code or ""
    if _AWS_WAVELENGTH.search(code):
        return "wavelength zone"
    if _AWS_LOCAL_ZONE.match(code):
        return "local zone"
    if code.startswith("us-gov-"):
        return "government"
    if code.startswith("eusc-"):
        return "sovereign"
    return PRIMARY


def load_geo(path: Path = GEO_CSV) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False, na_values={"lat": [""], "lon": [""]})


def annotate(df: pd.DataFrame, geo: pd.DataFrame | None = None) -> pd.DataFrame:
    """Add city, country, continent, lat, lon, market and region_type to rows keyed by
    provider + region. `mapped` says whether region_geo.csv knew the region."""
    geo = load_geo() if geo is None else geo
    cols = ["provider", "region"] + [c for c in GEO_COLUMNS if c in geo.columns]
    out = df.drop(columns=[c for c in GEO_COLUMNS if c in df.columns]).merge(
        geo[cols].assign(mapped=True), on=["provider", "region"], how="left")
    out["mapped"] = out["mapped"].eq(True)
    unknown = ~out["mapped"]
    aws = unknown & (out["provider"] == "AWS")
    out.loc[aws, "region_type"] = out.loc[aws, "region"].map(aws_zone_type)
    # An unmapped Azure or Google location is assumed to be a full region (and reported by
    # run_all.warnings so a row gets added); it has no market until then.
    out.loc[unknown & ~aws, "region_type"] = PRIMARY
    return out


def primary(df: pd.DataFrame, geo: pd.DataFrame | None = None) -> pd.DataFrame:
    """Rows in full commercial regions: no edge, extended, government or sovereign zones, and
    no region its provider prices without listing."""
    d = df if "region_type" in df.columns else annotate(df, geo)
    return d.loc[d["region_type"] == PRIMARY]


def unmapped(df: pd.DataFrame, geo: pd.DataFrame | None = None) -> list[str]:
    """Full regions that region_geo.csv does not list yet ("provider region")."""
    d = annotate(df[["provider", "region"]].drop_duplicates(), geo)
    d = d[~d["mapped"] & (d["region_type"] == PRIMARY)]
    return sorted(f"{p} {r}" for p, r in zip(d["provider"], d["region"]))
