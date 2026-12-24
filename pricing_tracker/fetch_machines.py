"""Fetch which regions have each GPU machine, at all three clouds.

A price list says what a machine would cost, not that it is there. In the week of 2026-12-21:

* Google's billing catalog priced the L4 in 40 full regions, because it prices a GPU by pricing
  location ("Americas", "Finland") and every region under the location carries the price; 18 had
  an L4 machine.
* Azure's price list had the RTX PRO 6000 in 22 regions; Microsoft's own availability table had
  it in 2. It also still priced series Microsoft retired in 2023 and 2026.
* AWS's price list still carried the G2, G3, G4ad, P2 and P3 families, which nobody can start.

Until 2026-12-23 the pages read every listed price as a region that sells the GPU.
labels.offered_as now keeps a price only where these lists have the machine.

Sources
  GCP    SkyPilot's public catalog (github.com/skypilot-org/skypilot-catalog), which its
         maintainers rebuild from the Compute Engine API, asking every zone for its machine types
         and attachable GPUs. Google's own version of that answer needs a signed-in project.
  AWS    the same catalog, which asks the EC2 API what each region offers, size by size. It
         leaves some regions out; for those, AWS's own page of instance types by Region, which
         names families and not sizes.
  Azure  Microsoft's public "Product Availability by Region" table. SkyPilot's Azure list was
         last rebuilt in September 2025, so it is not used.

The catalog's git history keeps the list as it stood on any day, and the Internet Archive has five
copies of Microsoft's table from 2026, so past weeks are held to the list of their time and not to
today's. AWS's list was not rebuilt between 2026-03-31 and 2026-07-13; the five weeks collected
before it came back use the first one after. AWS's page has no past copies here: earlier weeks use
the first one read, on 2026-12-24.

Checks made on 2026-12-23
  * GCP: gcloud-compute.com, built separately from the same API, names the same regions for every
    machine family both carry except A3 Mega, where this list has four more. Neither carries
    Google's GB200 and GB300 machines (labels.on_no_list).
  * AWS: in the regions both cover, the catalog has every family AWS's page has. It also has ten
    more pairs, all first seen in the weeks of 2026-12-07 to 2026-12-21.
  * Google ended support for the P100 on 2026-09-15 and AWS closed the G4ad to new launches on
    2026-09-01. Both leave the lists in the two weeks after, and stay in the price lists.

A list says the machine exists in the region, not that there is capacity or quota for it today.

    python fetch_machines.py              # the current lists, one line per machine
    python fetch_machines.py --backfill   # save the list in force for every past week
    python fetch_machines.py --check      # compare each list with a second source
"""
from __future__ import annotations

import datetime as dt
import email.utils
import functools
import io
import json
import os
import re
import sys

import pandas as pd
import requests

from common import HISTORY_DIR, MACHINE_DIR, MACHINE_SCHEMA, http_get, today_utc
from labels import AWS_GPU_FAMILY

CATALOG = "skypilot-org/skypilot-catalog"
COMMITS_API = f"https://api.github.com/repos/{CATALOG}/commits"
GCP_CHECK_URL = "https://gcloud-compute.com/machine-types-regions.csv"
AWS_REGIONS_URL = "https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-instance-regions.md"
AZURE_TABLE_URL = ("https://azure.microsoft.com/en-us/explore/global-infrastructure/"
                   "products-by-region/table")
# The Internet Archive's copies of that table since the tracker began, and the last before it.
AZURE_ARCHIVED = ("20260509163240", "20260819111417", "20261001064925", "20261110063147",
                  "20261215124054")

GCP_GPU_FAMILY = re.compile(r"^((?:a|g)\d+x?-[a-z]+)-")   # a3-highgpu-8g, g4-standard-48
ATTACHED_TO_N1 = {"T4", "V100", "P100", "P4", "K80"}      # GPUs added to an N1 machine
AZURE_GPU_SERIES = re.compile(r"^(?:Standard )?N[A-Z]")   # NDsr H100 v5-Series
AWS_REGION = re.compile(r"^## [^\n]*`([a-z0-9-]+)`\s*$(.*?)(?=^## |\Z)", re.M | re.S)

# A list with fewer regions than this for these machines is broken, not news.
MIN_REGIONS = {
    "GCP": {"g2-standard": 10, "a3-highgpu": 10, "g4-standard": 10},
    "AWS": {"g4dn": 15, "g5": 12, "p5": 8},
    "Azure": {"NCas T4 v3-Series": 20, "NVadsA10_v5-series": 20, "NDsr H100 v5-Series": 10},
}
MIN_AWS_PAGE_REGIONS = 30  # sections on AWS's page: it has 39, GovCloud and China included


def _finish(rows: pd.DataFrame, provider: str, day: str | None) -> pd.DataFrame:
    """Check the list, then return it in MACHINE_SCHEMA order."""
    regions = rows.groupby("machine")["region"].nunique()
    thin = [f"{m}: {regions.get(m, 0)} regions" for m, n in MIN_REGIONS[provider].items()
            if regions.get(m, 0) < n]
    if thin:
        raise ValueError(f"the {provider} machine list looks broken: " + ", ".join(thin))
    rows = rows.assign(snapshot_date=day or today_utc(), provider=provider)
    return (rows.reindex(columns=MACHINE_SCHEMA).sort_values(["machine", "region"])
                .reset_index(drop=True))


# --------------------------------------------------------------------------- SkyPilot's catalog


def list_version(cloud: str, day: str | None = None, max_age: int | None = None
                 ) -> tuple[str, str]:
    """(commit, YYYY-MM-DD) of the newest version of a cloud's list, or of the one in force on
    `day`. When that one was already older than `max_age` days, the first version after it."""
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    def versions(**when) -> list[tuple[str, str]]:
        params = {"path": f"catalogs/v8/{cloud}/vms.csv", "per_page": 100, **when}
        found = http_get(COMMITS_API, params=params, headers=headers, timeout=60,
                         label=f"{cloud} machines").json()
        return [(c["sha"], c["commit"]["committer"]["date"][:10]) for c in found]  # newest first

    found = versions(per_page=1, **({"until": f"{day}T23:59:59Z"} if day else {}))
    if day and max_age is not None:
        asked, today = dt.date.fromisoformat(day), dt.date.fromisoformat(today_utc())
        stale = not found or (asked - dt.date.fromisoformat(found[0][1])).days > max_age
        start = asked
        while stale and start < today:  # week by week, so one page always holds them all
            end = start + dt.timedelta(weeks=1)
            later = versions(since=f"{start}T23:59:59Z", until=f"{end}T23:59:59Z")
            if later:
                return later[-1]
            start = end
    if not found:
        raise LookupError(f"the catalog has no {cloud} version from on or before {day}")
    return found[0]


def _catalog(cloud: str, columns: list[str], day: str | None, max_age: int | None = None
             ) -> tuple[pd.DataFrame, str, str | None]:
    try:
        commit, list_date = list_version(cloud, day, max_age)
    except requests.HTTPError:
        if day:
            raise
        commit, list_date = "master", None  # GitHub's API is rate-limited; the file is not
    url = f"https://raw.githubusercontent.com/{CATALOG}/{commit}/catalogs/v8/{cloud}/vms.csv"
    text = http_get(url, timeout=120, label=f"{cloud} machines").text
    return pd.read_csv(io.StringIO(text), usecols=columns), commit, list_date


# --------------------------------------------------------------------------- Google Cloud


def gcp_rows(catalog: pd.DataFrame) -> pd.DataFrame:
    """One row per region and GPU machine family, with the zones that have it."""
    named = catalog[catalog["InstanceType"].notna() & catalog["AcceleratorName"].isna()]
    named = named.assign(machine=named["InstanceType"].str.extract(GCP_GPU_FAMILY, expand=False))
    attached = catalog[catalog["InstanceType"].isna()
                       & catalog["AcceleratorName"].isin(ATTACHED_TO_N1)]
    attached = attached.assign(machine="n1 + " + attached["AcceleratorName"])
    rows = pd.concat([named, attached]).dropna(subset=["machine"])
    return (rows.groupby(["machine", "Region"])["AvailabilityZone"]
                .agg(lambda zones: " ".join(sorted(set(zones)))).rename("zones").reset_index()
                .rename(columns={"Region": "region"}))


def fetch_gcp(day: str | None = None) -> pd.DataFrame:
    """Google's list today, or the one in force on `day`."""
    catalog, commit, list_date = _catalog(
        "gcp", ["InstanceType", "AcceleratorName", "Region", "AvailabilityZone"], day)
    rows = gcp_rows(catalog).assign(
        list_date=list_date, source=f"SkyPilot catalog v8 @ {commit[:12]} (Compute Engine API)")
    return _finish(rows, "GCP", day)


# --------------------------------------------------------------------------- AWS


def aws_rows(catalog: pd.DataFrame) -> pd.DataFrame:
    """One row per region and GPU family, with the sizes it is offered in."""
    parts = catalog["InstanceType"].astype(str).str.partition(".")
    rows = pd.DataFrame({"region": catalog["Region"], "machine": parts[0], "size": parts[2]})
    rows = rows[rows["machine"].str.match(AWS_GPU_FAMILY)]
    return (rows.groupby(["machine", "region"])["size"]
                .agg(lambda sizes: " ".join(sorted(set(sizes)))).rename("sizes").reset_index())


def aws_page_rows(markdown: str) -> pd.DataFrame:
    """The GPU families AWS's page lists for each region (it names no sizes)."""
    rows = []
    sections = AWS_REGION.findall(markdown)
    if len(sections) < MIN_AWS_PAGE_REGIONS:
        raise ValueError(f"AWS's page of instance types by Region looks changed: "
                         f"{len(sections)} region sections")
    for region, body in sections:
        listed = " | ".join(re.findall(r"\*\*[^*]+:\*\*(.*)", body)).replace("\\", "")
        families = {name.strip().lower() for name in listed.split("|")}
        rows += [(region, f) for f in families if AWS_GPU_FAMILY.match(f)]
    return pd.DataFrame(rows, columns=["region", "machine"])


@functools.lru_cache(maxsize=1)
def _aws_page() -> pd.DataFrame:
    return aws_page_rows(http_get(AWS_REGIONS_URL, timeout=60, label="AWS machines").text)


def fetch_aws(day: str | None = None) -> pd.DataFrame:
    """AWS's list today, or for `day`: the catalog, plus AWS's page for the regions it lacks."""
    catalog, commit, list_date = _catalog("aws", ["InstanceType", "Region"], day, max_age=14)
    asked = aws_rows(catalog).assign(
        list_date=list_date, source=f"SkyPilot catalog v8 @ {commit[:12]} (EC2 API)")
    page = _aws_page()
    page = page[~page["region"].isin(catalog["Region"])].assign(
        list_date=today_utc(), source="AWS documentation, EC2 instance types by Region")
    return _finish(pd.concat([asked, page], ignore_index=True), "AWS", day)


# --------------------------------------------------------------------------- Azure


def azure_rows(page: str) -> pd.DataFrame:
    """The N-series rows of Microsoft's table, which its page carries as one JSON array."""
    start = page.find("[", page.find("const data"))
    if "const data" not in page or start < 0:
        raise ValueError("Microsoft's availability page no longer carries its table as data")
    table = pd.DataFrame(json.JSONDecoder().raw_decode(page[start:])[0])
    vms = table[(table["OfferingName"] == "Virtual Machines")
                & table["ProductSkuName"].astype(str).str.match(AZURE_GPU_SERIES)]
    # "UAE Central *" (access restricted) and "Southeast Asia 3 **" (early access) keep their code.
    region = (vms["RegionName"].str.replace(r"[\s*]+$", "", regex=True)
              .str.replace(" ", "").str.lower())
    rows = pd.DataFrame({"region": region, "machine": vms["ProductSkuName"],
                         "status": vms["CurrentState"]})
    return rows[rows["region"] != "nonregional"].drop_duplicates(["region", "machine"])


def fetch_azure(archived: str | None = None) -> pd.DataFrame:
    """Microsoft's table today, or the Internet Archive's copy with this timestamp."""
    if archived:
        day = f"{archived[:4]}-{archived[4:6]}-{archived[6:8]}"
        page = http_get(f"https://web.archive.org/web/{archived}id_/{AZURE_TABLE_URL}",
                        timeout=180, label="Azure machines").text
        built, source = day, f"Microsoft, product availability by region (archived {day})"
    else:
        day = None
        reply = http_get(AZURE_TABLE_URL, timeout=120, label="Azure machines")
        page, changed = reply.text, reply.headers.get("Last-Modified")
        built = (email.utils.parsedate_to_datetime(changed).date().isoformat() if changed
                 else today_utc())
        source = "Microsoft, product availability by region"
    return _finish(azure_rows(page).assign(list_date=built, source=source), "Azure", day)


# --------------------------------------------------------------------------- command line


def backfill() -> None:
    """Save the list in force for every week GPU prices were collected, where there is none."""
    MACHINE_DIR.mkdir(parents=True, exist_ok=True)

    def save(rows: pd.DataFrame, path) -> None:
        rows.to_csv(path, index=False)
        print(f"{path.name}: {len(rows)} rows, {rows['region'].nunique()} regions, "
              f"list of {rows['list_date'].min()}")

    for provider, fetch in (("gcp", fetch_gcp), ("aws", fetch_aws)):
        for prices in sorted(HISTORY_DIR.glob(f"*_{provider}.csv")):
            out = MACHINE_DIR / f"{prices.name[:10]}_{provider}-machines.csv"
            if not out.exists():
                save(fetch(prices.name[:10]), out)
    for copy in AZURE_ARCHIVED:
        out = MACHINE_DIR / f"{copy[:4]}-{copy[4:6]}-{copy[6:8]}_azure-machines.csv"
        if not out.exists():
            save(fetch_azure(copy), out)


def _compare(name: str, ours: pd.DataFrame, other: pd.DataFrame) -> None:
    for machine, d in other.groupby("machine"):
        a, b = set(ours.loc[ours["machine"] == machine, "region"]), set(d["region"])
        verdict = ("same regions" if a == b else
                   f"only here {sorted(a - b)}, only there {sorted(b - a)}")
        print(f"{name} {machine}: {len(a)} regions here, {len(b)} there: {verdict}")


def check() -> None:
    """Print where Google's and AWS's lists disagree with a second source."""
    text = http_get(GCP_CHECK_URL, timeout=120, label="gcloud-compute.com").text
    other = pd.read_csv(io.StringIO(text), usecols=["name", "region"])
    other["machine"] = other["name"].str.extract(GCP_GPU_FAMILY, expand=False)
    _compare("GCP", fetch_gcp(), other.dropna(subset=["machine"]))
    catalog, _, _ = _catalog("aws", ["InstanceType", "Region"], None)
    page = _aws_page()
    _compare("AWS", aws_rows(catalog), page[page["region"].isin(catalog["Region"])])


if __name__ == "__main__":
    if "--backfill" in sys.argv:
        backfill()
    elif "--check" in sys.argv:
        check()
    else:
        for df in (fetch_gcp(), fetch_aws(), fetch_azure()):
            print(df.groupby("machine")["region"].agg(["nunique", " ".join]).to_string())
            print(f"\n{df['provider'].iloc[0]}: list of {df['list_date'].min()}, "
                  f"{df['region'].nunique()} regions\n")
