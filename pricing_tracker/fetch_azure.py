"""Fetch Azure GPU VM retail prices from the public (keyless) Retail Prices API.

API docs: https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices
Covers the N-series GPU families (NC/ND/NV/NG), Linux, pay-as-you-go + Spot.
"""
from __future__ import annotations

import re
import time

from common import finalize, http_get, warn
from labels import AZURE_GPU_COUNT

API = "https://prices.azure.com/api/retail/prices"

# The API allows about ten requests per rolling minute per caller and reports the budget
# in these headers. GitHub runners share IP addresses, so the budget can be spent before
# our first request; on 2026-12-01 and 2026-12-08 the fetch died on a 429 and both weeks of
# Azure prices were lost. Now a spent budget is waited out (here) and a 429 is retried
# after the delay the API asks for (common.http_get).
REMAINING_HEADER = "x-ms-ratelimit-remaining-retailPrices-requests"
RETRY_AFTER_HEADER = "x-ms-ratelimit-retailPrices-retry-after"

FILTER = (
    "serviceName eq 'Virtual Machines' and priceType eq 'Consumption' and ("
    "contains(armSkuName,'Standard_NC') or "
    "contains(armSkuName,'Standard_ND') or "
    "contains(armSkuName,'Standard_NV') or "
    "contains(armSkuName,'Standard_NG'))"
)

# Order matters: first match wins (newest/most specific first).
GPU_MODEL_PATTERNS = [
    (re.compile(r"GB300", re.I), "GB300"),
    (re.compile(r"GB200", re.I), "GB200"),
    (re.compile(r"RTXPRO6000|RTX PRO 6000", re.I), "RTX PRO 6000"),
    (re.compile(r"H200", re.I), "H200"),
    (re.compile(r"H100", re.I), "H100"),
    (re.compile(r"A100", re.I), "A100"),
    (re.compile(r"MI300X", re.I), "MI300X"),
    (re.compile(r"MI300A", re.I), "MI300A"),
    (re.compile(r"T4", re.I), "T4"),
    (re.compile(r"A10", re.I), "A10"),
    (re.compile(r"L40S", re.I), "L40S"),
    (re.compile(r"V620", re.I), "V620"),
    (re.compile(r"V710", re.I), "V710"),
    (re.compile(r"_NC\d+r?s?_v3|NCv3", re.I), "V100"),
    (re.compile(r"ND40r?s_v2", re.I), "V100"),
    (re.compile(r"_NC\d+r?s?_v2|NCv2", re.I), "P100"),
    (re.compile(r"_ND\d+r?s($|_)|NDs", re.I), "P40"),
    (re.compile(r"_NV\d+s?_v3|_NV\d+($|_)", re.I), "M60"),
    (re.compile(r"_NC\d+r?($|_)", re.I), "K80"),
    (re.compile(r"_NV\d+as_v4", re.I), "MI25"),
]

# GPUs per VM live in labels.AZURE_GPU_COUNT (shared with the history re-labelling).
GPU_COUNT = AZURE_GPU_COUNT


def classify_model(arm_sku: str, product: str) -> str | None:
    text = f"{arm_sku} {product}"
    for pattern, model in GPU_MODEL_PATTERNS:
        if pattern.search(text):
            return model
    return None


def pace(resp, sleep=time.sleep) -> float:
    """Wait out the rate-limit window when the response says the budget is spent."""
    try:
        remaining = int(resp.headers.get(REMAINING_HEADER, "10"))
    except ValueError:
        return 0.0
    if remaining > 1:
        return 0.0
    try:
        wait = float(resp.headers.get(RETRY_AFTER_HEADER, "60")) + 1
    except ValueError:
        wait = 61.0
    sleep(wait)
    return wait


def pages(filter_expr: str, label: str = "Azure"):
    """Yield every page of Items for an OData filter, staying inside the rate limit."""
    url, params = API, {"$filter": filter_expr, "currencyCode": "USD"}
    while url:
        resp = http_get(url, params=params, timeout=120, label=label)
        payload = resp.json()
        yield payload.get("Items", [])
        url, params = payload.get("NextPageLink"), None
        if url:
            pace(resp)


def fetch():
    rows, unnamed = [], set()
    for items in pages(FILTER):
        for item in items:
            product = item.get("productName", "")
            sku_name = item.get("skuName", "")
            if "Windows" in product or "Low Priority" in sku_name:
                continue
            if "CloudServices" in product or "Dedicated Host" in product:
                continue
            arm_sku = item.get("armSkuName", "")
            if not arm_sku:
                continue
            model = classify_model(arm_sku, product)
            if model is None:
                unnamed.add(arm_sku)
                continue  # not an identifiable GPU SKU
            rows.append({
                "region": item.get("armRegionName", ""),
                "sku": arm_sku,
                "gpu_model": model,
                "gpu_count": GPU_COUNT.get(arm_sku),
                "price_type": "spot" if sku_name.endswith("Spot") else "ondemand",
                "price_usd_hour": item.get("retailPrice"),
            })
    if unnamed:  # how the RTX PRO 6000 sizes went uncollected until 2026-12-24
        warn(f"Azure: {len(unnamed)} N-series size(s) skipped, no pattern names their "
             "accelerator: " + "; ".join(sorted(unnamed)[:5]))
    return finalize(rows, provider="Azure", source="prices.azure.com retail API")


if __name__ == "__main__":
    df = fetch()
    print(df.groupby(["gpu_model", "price_type"]).size().to_string())
    print(f"\n{len(df)} rows, {df['region'].nunique()} regions")
