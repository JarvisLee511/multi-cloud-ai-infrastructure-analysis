"""Fetch general cloud prices by region: a 4 vCPU / 16 GiB VM, standard object storage,
internet egress, and what Google bills a GPU machine's host at: vCPU, RAM and Local SSD.

One dataset per provider (aws-general, azure-general, gcp-general), collected weekly like the
GPU prices and saved as data/general_history/YYYY-MM-DD_<provider>-general.csv. Rows are long:
one price per (region, product, sku, price_type, tier_start).

Products
  vm        general-purpose 4 vCPU / 16 GiB Linux VM, USD per hour: AWS m6i.xlarge and Azure
            D4s_v5. Google prices n2-standard-4 as 4 N2 vCPUs + 16 GiB of N2 RAM, so its VM
            price is assembled from the host rows (general.py).
  host_cpu  Google only, USD per vCPU-hour, by machine family (A2, A3, A3Plus = A3 Mega,
            A3Ultra, G2, G4, N1, N2). Google bills a GPU VM as GPU + vCPUs + RAM, so these
            rates complete its like-for-like GPU prices (classes.py).
  host_ram  Google only, USD per GiB-hour, same families.
  host_ssd  Google only, USD per GiB-month of the Local SSD that comes attached to its A2 Ultra
            and A3 machines (from 2026-12-24). G4's own SSD is listed at $0, so it needs no row.
  storage   standard-class object storage, USD per GB-month, by volume tier: Amazon S3
            Standard, Azure Blob Storage Hot LRS (general-purpose v2), Google Cloud Storage
            Standard (regional buckets).
  egress    data transfer out to the internet, USD per GB, by monthly volume tier. AWS and
            Azure charge by source region only; Google's premium tier also depends on where
            the traffic goes, and the rows kept are traffic to the source region's own part
            of the world (GCP_DESTINATIONS).
"""
from __future__ import annotations

import re
import sys

import pandas as pd

import fetch_aws
import fetch_azure
import fetch_gcp
import regions
from common import finalize_general, http_get

# --------------------------------------------------------------------------- AWS

AWS_VM = "m6i.xlarge"
AWS_LOCATIONS_URL = "https://b0.p.awsstatic.com/locations/1.0/aws/current/locations.json"
AWS_S3_URL = "https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/s3/USD/current/s3.json"
AWS_TRANSFER_URL = ("https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/datatransfer/"
                    "USD/current/datatransfer.json")
# S3 Standard storage tiers, by the GB-month volume where each starts.
AWS_S3_TIERS = {
    "Standard Storage First 50 TB per GB Mo": 0,
    "Standard Storage Next 450 TB per GB Mo": 51_200,
    "Standard Storage Over 500 TB per GB Mo": 512_000,
}
# Internet egress tiers; each entry carries its own StartingRange in GB. AWS also waives the
# first 100 GB a month, but per account across all regions, so it is not in these files.
AWS_EGRESS_TIERS = [
    "DataTransfer External Outbound Next 10 TB",
    "DataTransfer External Outbound Next 40 TB",
    "DataTransfer External Outbound Next 100 TB",
    "DataTransfer External Outbound Greater than 150 TB",
]


def _aws_codes(locations: dict) -> dict[str, str]:
    """AWS display name ("US East (N. Virginia)") -> region code, full regions only."""
    return {name: loc["code"] for name, loc in locations.items()
            if loc.get("type") == "AWS Region" and loc.get("code")}


def aws_rows(instances: list, locations: dict, s3: dict, transfer: dict) -> list[dict]:
    rows = []
    for inst in instances:
        if inst.get("instance_type") != AWS_VM:
            continue
        for region, by_os in (inst.get("pricing") or {}).items():
            linux = (by_os or {}).get("linux") or {}
            for price_type, value in (("ondemand", linux.get("ondemand")),
                                      ("spot", fetch_aws._spot_price(linux))):
                if value not in (None, "", "N/A"):
                    rows.append({"region": region, "product": "vm", "sku": AWS_VM,
                                 "price_type": price_type, "unit": "hour", "tier_start": 0,
                                 "price_usd": value})
    codes = _aws_codes(locations)
    for name, prices in (s3.get("regions") or {}).items():
        code = codes.get(name)
        if code is None:
            continue  # CloudFront edge groups ("EU", "NA") and regions not yet in locations
        for key, start in AWS_S3_TIERS.items():
            if key in prices:
                rows.append({"region": code, "product": "storage", "sku": "S3 Standard",
                             "price_type": "ondemand", "unit": "gb_month",
                             "tier_start": start, "price_usd": prices[key]["price"]})
    for name, prices in (transfer.get("regions") or {}).items():
        code = codes.get(name)
        if code is None:
            continue
        for key in AWS_EGRESS_TIERS:
            if key in prices:
                rows.append({"region": code, "product": "egress", "sku": "Internet egress",
                             "price_type": "ondemand", "unit": "gb",
                             "tier_start": float(prices[key].get("StartingRange") or 0),
                             "price_usd": prices[key]["price"]})
    return rows


def fetch_aws_general() -> pd.DataFrame:
    get = lambda url: http_get(url, timeout=300, label="AWS general").json()  # noqa: E731
    rows = aws_rows(get(fetch_aws.URL), get(AWS_LOCATIONS_URL), get(AWS_S3_URL),
                    get(AWS_TRANSFER_URL))
    return finalize_general(rows, provider="AWS",
                            source="instances.vantage.sh + AWS public price files")


# --------------------------------------------------------------------------- Azure

AZURE_VM = "Standard_D4s_v5"
AZURE_FILTERS = {
    "vm": (f"serviceName eq 'Virtual Machines' and priceType eq 'Consumption' "
           f"and armSkuName eq '{AZURE_VM}'"),
    "storage": ("serviceName eq 'Storage' and priceType eq 'Consumption' "
                "and productName eq 'General Block Blob v2' and skuName eq 'Hot LRS' "
                "and meterName eq 'Hot LRS Data Stored'"),
    # Microsoft-network routing is the default; "Routing Preference: Internet" is a cheaper
    # opt-in over the public internet.
    "egress": ("serviceName eq 'Bandwidth' and priceType eq 'Consumption' "
               "and productName eq 'Rtn Preference: MGN' "
               "and meterName eq 'Standard Data Transfer Out'"),
}


def azure_rows(product: str, items: list) -> list[dict]:
    rows = []
    for item in items:
        region = item.get("armRegionName") or ""
        if not region or region.lower() == "global":
            continue  # "Global" is a billing roll-up, not a place
        tier = float(item.get("tierMinimumUnits") or 0)
        price = item.get("retailPrice")
        if product == "vm":
            sku_name = item.get("skuName", "")
            if "Windows" in item.get("productName", "") or "Low Priority" in sku_name:
                continue
            rows.append({"region": region, "product": "vm", "sku": AZURE_VM,
                         "price_type": "spot" if sku_name.endswith("Spot") else "ondemand",
                         "unit": "hour", "tier_start": tier, "price_usd": price})
        elif product == "storage":
            rows.append({"region": region, "product": "storage", "sku": "Blob Hot LRS",
                         "price_type": "ondemand", "unit": "gb_month", "tier_start": tier,
                         "price_usd": price})
        else:
            rows.append({"region": region, "product": "egress", "sku": "Internet egress",
                         "price_type": "ondemand", "unit": "gb", "tier_start": tier,
                         "price_usd": price})
    return rows


def fetch_azure_general() -> pd.DataFrame:
    rows = []
    for product, expr in AZURE_FILTERS.items():
        for items in fetch_azure.pages(expr, label="Azure general"):
            rows += azure_rows(product, items)
    return finalize_general(rows, provider="Azure", source="prices.azure.com retail API")


# --------------------------------------------------------------------------- Google Cloud

GCP_STORAGE_API = "https://cloudbilling.googleapis.com/v1/services/95FF-2EF5-5EA1/skus"
GCP_HOST = re.compile(r"^(Spot Preemptible )?(A2|A3|A3Plus|A3Ultra|G2|G4|N1 Predefined|N2) "
                      r"Instance (Core|Ram) running in ")
GCP_LOCAL_SSD = re.compile(r"^SSD backed Local Storage( attached to Spot Preemptible VMs)?( in .+)?$")
GCP_EGRESS = re.compile(r"^Network Internet Data Transfer Out from (.+) to (.+)$")
# Premium-tier egress destination kept for each source continent (first one priced wins).
GCP_DESTINATIONS = {
    "North America": ["Americas"],
    "South America": ["South America", "Americas"],
    "Europe": ["EMEA", "Emea", "Western Europe"],
    "Middle East": ["Middle East", "EMEA", "Emea"],
    "Africa": ["Africa", "EMEA", "Emea"],
    "Asia": ["Apac(Excluding Korea and Indonesia)", "APAC", "Apac"],
    "Oceania": ["Australia", "APAC", "Apac"],
}


def _tiers(sku: dict) -> list[tuple[float, float]]:
    infos = sku.get("pricingInfo") or []
    if not infos:
        return []
    rates = (infos[0].get("pricingExpression") or {}).get("tieredRates") or []
    return [(float(r.get("startUsageAmount") or 0),
             float((r.get("unitPrice") or {}).get("units") or 0)
             + float((r.get("unitPrice") or {}).get("nanos") or 0) / 1e9) for r in rates]


def gcp_compute_rows(skus: list, continent_of: dict[str, str]) -> list[dict]:
    rows, egress = [], {}
    for sku in skus:
        desc = sku.get("description", "")
        cat = sku.get("category") or {}
        host = GCP_HOST.match(desc)
        if host:
            tiers = _tiers(sku)
            if not tiers:
                continue
            family = host.group(2).replace(" Predefined", "")
            spot = bool(host.group(1)) or cat.get("usageType") == "Preemptible"
            product, unit = (("host_cpu", "vcpu_hour") if host.group(3) == "Core"
                             else ("host_ram", "gib_hour"))
            for region in sku.get("serviceRegions") or []:
                rows.append({"region": region, "product": product, "sku": family,
                             "price_type": "spot" if spot else "ondemand", "unit": unit,
                             "tier_start": 0, "price_usd": tiers[-1][1]})
            continue
        ssd = GCP_LOCAL_SSD.match(desc)
        if ssd:
            tiers = _tiers(sku)
            for region in (sku.get("serviceRegions") or []) if tiers else []:
                rows.append({"region": region, "product": "host_ssd", "sku": "Local SSD",
                             "price_type": "spot" if ssd.group(1) else "ondemand",
                             "unit": "gib_month", "tier_start": 0, "price_usd": tiers[-1][1]})
            continue
        if cat.get("resourceGroup") == "PremiumInternetEgress":
            m = GCP_EGRESS.match(desc)
            tiers = _tiers(sku)
            if m and tiers:
                for region in sku.get("serviceRegions") or []:
                    egress.setdefault(region, {})[m.group(2)] = tiers
    for region, by_dest in egress.items():
        continent = continent_of.get(region)
        if continent is None:
            print(f"[GCP general] {region}: not in region_geo.csv, egress skipped",
                  file=sys.stderr)
            continue
        dest = next((d for d in GCP_DESTINATIONS.get(continent, []) if d in by_dest), None)
        if dest is None:
            continue  # e.g. us-east7 lists only three special destinations
        for start, price in by_dest[dest]:
            rows.append({"region": region, "product": "egress",
                         "sku": f"Premium tier to {dest}", "price_type": "ondemand",
                         "unit": "gb", "tier_start": start, "price_usd": price})
    return rows


def gcp_storage_rows(skus: list) -> list[dict]:
    rows = []
    for sku in skus:
        cat = sku.get("category") or {}
        if not sku.get("description", "").startswith("Standard Storage"):
            continue
        if cat.get("resourceGroup") != "RegionalStorage" or cat.get("usageType") != "OnDemand":
            continue
        tiers = _tiers(sku)
        if not tiers:
            continue
        for region in sku.get("serviceRegions") or []:
            # The marginal rate: "US Regional" waives its first 5 GiB.
            rows.append({"region": region, "product": "storage", "sku": "GCS Standard",
                         "price_type": "ondemand", "unit": "gb_month", "tier_start": 0,
                         "price_usd": tiers[-1][1]})
    return rows


def _gcp_skus(url: str, params: dict, headers: dict) -> list:
    out, token = [], None
    while True:
        query = {**params, "pageSize": 5000, **({"pageToken": token} if token else {})}
        payload = http_get(url, params=query, headers=headers, timeout=120,
                           label="GCP general").json()
        out += payload.get("skus", [])
        token = payload.get("nextPageToken")
        if not token:
            return out


def fetch_gcp_general() -> pd.DataFrame:
    params, headers = fetch_gcp._auth()
    geo = regions.load_geo()
    continent_of = dict(zip(geo.loc[geo["provider"] == "GCP", "region"],
                            geo.loc[geo["provider"] == "GCP", "continent"]))
    rows = gcp_compute_rows(_gcp_skus(fetch_gcp.API, params, headers), continent_of)
    rows += gcp_storage_rows(_gcp_skus(GCP_STORAGE_API, params, headers))
    return finalize_general(rows, provider="GCP", source="Cloud Billing Catalog API")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "aws"
    df = {"aws": fetch_aws_general, "azure": fetch_azure_general,
          "gcp": fetch_gcp_general}[which]()
    print(df.groupby(["product", "sku", "price_type"])["region"].nunique().to_string())
    print(f"\n{len(df)} rows")
