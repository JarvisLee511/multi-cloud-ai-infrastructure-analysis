"""General cloud prices by region, made comparable across providers.

fetch_general.py collects the raw rows. This module turns them into the three numbers a buyer
compares (a 4 vCPU / 16 GiB VM per hour, standard object storage per GB-month, internet egress
per GB) and prices a simple monthly workload with each provider's volume tiers.

Google sells its general-purpose VM as vCPUs plus RAM, so its n2-standard-4 is
4 x N2 vCPU + 16 x N2 GiB at the region's rates; AWS m6i.xlarge and Azure D4s_v5 are priced
whole. All three are current-generation Intel general-purpose machines with 4 vCPUs and
16 GiB, Linux, no local disk and no sustained-use or committed discount.
"""
from __future__ import annotations

import pandas as pd

import regions

GCP_VM = ("N2", 4, 16)  # family, vCPUs, GiB: n2-standard-4
VM_NAMES = {"AWS": "m6i.xlarge", "Azure": "D4s_v5", "GCP": "n2-standard-4"}
HOURS_PER_MONTH = 730

# Free internet egress a month that the regional price lists leave out. AWS gives 100 GB a month
# across the whole account (all services and regions except China and GovCloud; AWS Global
# Network FAQs). Azure's first 100 GB is already a $0 tier in its list, and Google's Premium
# Tier has no general allowance beyond the 1 GB its free-tier regions list.
FREE_EGRESS_GB = {"AWS": 100.0}


def latest_general(general: pd.DataFrame) -> pd.DataFrame:
    """Each provider's latest general snapshot."""
    if general.empty:
        return general
    last = general.groupby("provider")["week_of"].transform("max")
    return general.loc[general["week_of"] == last]


def vm_prices(general: pd.DataFrame) -> pd.DataFrame:
    """Hourly price of the 4 vCPU / 16 GiB VM per (week, provider, region, price type)."""
    g = general
    whole = g[g["product"] == "vm"][["week_of", "provider", "region", "price_type", "price_usd"]]
    host = g[(g["provider"] == "GCP") & (g["sku"] == GCP_VM[0])
             & g["product"].isin(["host_cpu", "host_ram"])]
    if not host.empty:
        wide = host.pivot_table(index=["week_of", "provider", "region", "price_type"],
                                columns="product", values="price_usd", aggfunc="min")
        wide = (wide.reindex(columns=["host_cpu", "host_ram"])
                    .dropna(subset=["host_cpu", "host_ram"]).reset_index())
        wide["price_usd"] = GCP_VM[1] * wide["host_cpu"] + GCP_VM[2] * wide["host_ram"]
        whole = pd.concat([whole, wide[whole.columns]], ignore_index=True)
    whole = whole.assign(machine=whole["provider"].map(VM_NAMES))
    return whole.rename(columns={"price_usd": "usd_per_hour"}).reset_index(drop=True)


def storage_prices(general: pd.DataFrame) -> pd.DataFrame:
    """First-tier standard object storage, USD per GB-month, per (week, provider, region)."""
    s = general[general["product"] == "storage"]
    s = s.loc[s.groupby(["week_of", "provider", "region"])["tier_start"].idxmin()]
    return (s[["week_of", "provider", "region", "sku", "price_usd"]]
            .rename(columns={"price_usd": "usd_per_gb_month"}).reset_index(drop=True))


def tiers(general: pd.DataFrame, product: str) -> pd.DataFrame:
    """Volume tiers per (week, provider, region) as sorted lists of [start_gb, usd_per_gb]."""
    t = general[general["product"] == product].sort_values("tier_start")
    out = (t.groupby(["week_of", "provider", "region", "sku"])
            .apply(lambda d: [[float(a), float(b)] for a, b in zip(d["tier_start"], d["price_usd"])],
                   include_groups=False)
            .rename("tiers").reset_index())
    return out


def tiered_cost(tier_list: list[list[float]], volume: float) -> float:
    """Cost of `volume` units under graduated tiers [[start, price], ...] (sorted by start)."""
    cost = 0.0
    for i, (start, price) in enumerate(tier_list):
        end = tier_list[i + 1][0] if i + 1 < len(tier_list) else float("inf")
        if volume <= start:
            break
        cost += (min(volume, end) - start) * price
    return cost


def egress_at(tier_list: list[list[float]], volume: float) -> float:
    """Average USD per GB for a monthly egress volume (0 if volume is 0)."""
    return tiered_cost(tier_list, volume) / volume if volume else 0.0


def with_allowance(provider: str, tier_list: list[list[float]]) -> list[list[float]]:
    """Egress tiers with the provider's account-wide free allowance put in front as a $0 tier,
    so cost(v) = listed cost(v) - listed cost(min(v, allowance))."""
    free = FREE_EGRESS_GB.get(provider, 0.0)
    if not free or not tier_list:
        return tier_list
    out = [[0.0, 0.0]]
    for i, (start, price) in enumerate(tier_list):
        end = tier_list[i + 1][0] if i + 1 < len(tier_list) else float("inf")
        if end > free:
            out.append([max(start, free), price])
    return out


def egress_tiers(general: pd.DataFrame) -> pd.DataFrame:
    """Internet egress tiers per (week, provider, region) with free allowances applied."""
    eg = tiers(general, "egress")
    eg["tiers"] = [with_allowance(p, t) for p, t in zip(eg["provider"], eg["tiers"])]
    return eg


def region_table(general: pd.DataFrame, egress_gb: float = 5_000) -> pd.DataFrame:
    """Latest general prices per full region: VM on-demand and spot per hour, storage per
    GB-month, and the average egress price per GB at `egress_gb` a month."""
    lat = latest_general(general)
    vm = vm_prices(lat).pivot_table(index=["provider", "region"], columns="price_type",
                                    values="usd_per_hour", aggfunc="min")
    vm = vm.rename(columns={"ondemand": "vm_ondemand", "spot": "vm_spot"}).reset_index()
    st = storage_prices(lat)[["provider", "region", "usd_per_gb_month"]]
    eg = egress_tiers(lat)
    eg["egress_per_gb"] = eg["tiers"].map(lambda t: egress_at(t, egress_gb))
    out = (vm.merge(st, on=["provider", "region"], how="outer")
             .merge(eg[["provider", "region", "egress_per_gb"]], on=["provider", "region"],
                    how="outer"))
    return regions.primary(regions.annotate(out)).reset_index(drop=True)
