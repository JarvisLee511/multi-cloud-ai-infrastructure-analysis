"""Like-for-like GPU prices: what one reference machine costs, per GPU-hour, all in.

The per-GPU prices elsewhere divide each provider's own SKU by its GPU count, and those are
different products. AWS and Azure sell whole VMs: the GPUs come with their vCPUs, RAM and local
disks. Google bills the GPU, the host VM's vCPUs and RAM, and the Local SSD that comes attached
to its larger machines each on their own (its A4 B200 "GPU slice" is the exception: everything
is included). So a Google GPU SKU next to an AWS instance leaves out the host, about $1.26 of
the $11.06 an a3-highgpu-8g costs per GPU-hour.

Each class names the machine a buyer would actually pick for the job at each provider and
prices it complete:

    AWS, Azure   instance price / GPUs
    Google       GPU SKU + (vCPUs x family vCPU rate + GiB x family RAM rate
                            + SSD GiB x Local SSD rate / 730 hours) / GPUs

Shapes are the providers' own: AWS from the Vantage mirror of the AWS Price List, Azure and
Google from their machine-type documentation (checked 2026-12-23). Where the providers'
machines differ (Azure's 1x H100 is the 94GB H100 NVL; the RTX PRO 6000 hosts range from 8 to
144 vCPUs) the shape travels with the price so a page can show it.

A price counts only where and how the machine can be bought. Every price is held to the regions
whose list of machines had it that week (labels.offered_as), and `sold` says how each machine is
offered: Google has no on-demand sale of its H200 and B200 machines (Spot, DWS or a reservation
only) or of the A3 High sizes with fewer than eight GPUs (Spot or DWS only). The rate a
reservation is billed at is priced as "reserved", so a page can quote it without calling it
on-demand.

Google's host rates are collected weekly from 2026-12-23 (gcp-general; Local SSD from the 24th).
Earlier weeks reuse the first collected rates and are flagged `host_backfilled`. For on-demand
that moves nothing: from 2026-06-10 to then Google did not change one on-demand GPU list price.
For Spot, whose rates Google resets as often as monthly, the host part of the earlier weeks is
an approximation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from general import HOURS_PER_MONTH
from labels import ondemand_sku, spot_at_par

PRICE_TYPES = ("ondemand", "spot", "reserved")


@dataclass(frozen=True)
class Machine:
    name: str                    # instance type, VM size or machine type
    gpus: int
    vcpus: int | None            # None: not published separately (host included in price)
    ram_gib: float | None
    gpu: str                     # GPU variant, e.g. "H100 SXM 80GB"
    sold: tuple[str, ...] = ("ondemand", "spot")  # the price types it can be bought at
    gpu_sku: str | None = None   # Google: regex on the on-demand GPU SKU text
    host: str | None = None      # Google: host family billed per vCPU and GiB; None = included
    ssd_gib: int = 0             # Google: attached Local SSD, billed on top of the host
    family: str | None = None    # Google: the machine as fetch_machines.py lists it by region


@dataclass(frozen=True)
class GpuClass:
    id: str
    label: str
    model: str                   # gpu_model as the tracker labels it
    machines: dict[str, Machine] = field(default_factory=dict)


def _gcp(name, gpus, vcpus, ram, gpu, sku_prefix, host, ssd_gib=0, sold=("ondemand", "spot"),
         family=None):
    return Machine(name, gpus, vcpus, ram, gpu, sold,
                   gpu_sku=rf"^{re.escape(sku_prefix)} running in ", host=host, ssd_gib=ssd_gib,
                   family=family or name.rpartition("-")[0])


RESERVATION_ONLY = ("spot", "reserved")


CLASSES = [
    GpuClass("8x-h100", "8x H100 training node", "H100", {
        "AWS": Machine("p5.48xlarge", 8, 192, 2048, "H100 SXM 80GB"),
        "Azure": Machine("Standard_ND96isr_H100_v5", 8, 96, 1900, "H100 SXM 80GB"),
        "GCP": _gcp("a3-highgpu-8g", 8, 208, 1872, "H100 SXM 80GB", "Nvidia H100 80GB GPU", "A3",
                    ssd_gib=6000),
    }),
    GpuClass("1x-h100", "1x H100", "H100", {
        "AWS": Machine("p5.4xlarge", 1, 16, 256, "H100 SXM 80GB"),
        "Azure": Machine("Standard_NC40ads_H100_v5", 1, 40, 320, "H100 NVL 94GB"),
        "GCP": _gcp("a3-highgpu-1g", 1, 26, 234, "H100 SXM 80GB", "Nvidia H100 80GB GPU", "A3",
                    ssd_gib=750, sold=("spot",)),
    }),
    GpuClass("8x-h200", "8x H200 training node", "H200", {
        "AWS": Machine("p5en.48xlarge", 8, 192, 2048, "H200 141GB"),
        "Azure": Machine("Standard_ND96isr_H200_v5", 8, 96, 1850, "H200 141GB"),
        "GCP": _gcp("a3-ultragpu-8g", 8, 224, 2952, "H200 141GB", "H200 141GB GPU", "A3Ultra",
                    ssd_gib=12000, sold=RESERVATION_ONLY),
    }),
    GpuClass("8x-b200", "8x B200 training node", "B200", {
        "AWS": Machine("p6-b200.48xlarge", 8, 192, 2048, "B200 180GB"),
        "GCP": _gcp("a4-highgpu-8g", 8, None, None, "B200 180GB",
                    "A4 Nvidia B200 (1 gpu slice)", None, sold=RESERVATION_ONLY),
    }),
    GpuClass("8x-a100-80", "8x A100 80GB node", "A100-80GB", {
        "AWS": Machine("p4de.24xlarge", 8, 96, 1152, "A100 SXM 80GB"),
        "Azure": Machine("Standard_ND96amsr_A100_v4", 8, 96, 1900, "A100 SXM 80GB"),
        "GCP": _gcp("a2-ultragpu-8g", 8, 96, 1360, "A100 SXM 80GB",
                    "Nvidia Tesla A100 80GB GPU", "A2", ssd_gib=3000),
    }),
    GpuClass("8x-a100-40", "8x A100 40GB node", "A100", {
        "AWS": Machine("p4d.24xlarge", 8, 96, 1152, "A100 SXM 40GB"),
        "Azure": Machine("Standard_ND96asr_v4", 8, 96, 900, "A100 SXM 40GB"),
        "GCP": _gcp("a2-highgpu-8g", 8, 96, 680, "A100 SXM 40GB", "Nvidia Tesla A100 GPU", "A2"),
    }),
    GpuClass("1x-rtx-pro-6000", "1x RTX PRO 6000", "RTX PRO 6000", {
        "AWS": Machine("g7e.2xlarge", 1, 8, 64, "RTX PRO 6000 96GB"),
        "Azure": Machine("Standard_NC144lds_xl_RTXPRO6000BSE_v6", 1, 144, 264,
                         "RTX PRO 6000 96GB"),
        "GCP": _gcp("g4-standard-48", 1, 48, 180, "RTX PRO 6000 96GB", "RTX 6000 96GB", "G4"),
    }),
    GpuClass("1x-l4", "1x L4 inference VM", "L4", {
        "AWS": Machine("g6.xlarge", 1, 4, 16, "L4 24GB"),
        "GCP": _gcp("g2-standard-4", 1, 4, 16, "L4 24GB", "Nvidia L4 GPU", "G2"),
    }),
    GpuClass("1x-t4", "1x T4 inference VM", "T4", {
        "AWS": Machine("g4dn.xlarge", 1, 4, 16, "T4 16GB"),
        "Azure": Machine("Standard_NC4as_T4_v3", 1, 4, 28, "T4 16GB"),
        "GCP": _gcp("n1-standard-4 + 1 T4", 1, 4, 15, "T4 16GB", "Nvidia Tesla T4 GPU", "N1",
                    family="n1 + T4"),
    }),
]
BY_ID = {c.id: c for c in CLASSES}

OUT_COLUMNS = ["week_of", "class_id", "provider", "region", "price_type", "machine", "gpus",
               "gpu_part", "host_part", "price_per_gpu", "host_backfilled"]


def _host_rates(general: pd.DataFrame) -> pd.DataFrame:
    """Google host rates, one row per (week_of, region, family, rate_type)."""
    g = general[(general["provider"] == "GCP")
                & general["product"].isin(["host_cpu", "host_ram"])]
    if g.empty:
        return pd.DataFrame(columns=["week_of", "region", "family", "rate_type",
                                     "host_cpu", "host_ram"])
    wide = (g.pivot_table(index=["week_of", "region", "sku", "price_type"], columns="product",
                          values="price_usd", aggfunc="min").reset_index()
             .reindex(columns=["week_of", "region", "sku", "price_type", "host_cpu", "host_ram"]))
    return (wide.dropna(subset=["host_cpu", "host_ram"])
                .rename(columns={"sku": "family", "price_type": "rate_type"}))


def _ssd_rates(general: pd.DataFrame) -> pd.DataFrame:
    """Google Local SSD, USD per GiB-month, one row per (week_of, region, rate_type)."""
    g = general[(general["provider"] == "GCP") & (general["product"] == "host_ssd")]
    return (g.groupby(["week_of", "region", "price_type"], as_index=False)["price_usd"].min()
             .rename(columns={"price_type": "rate_type", "price_usd": "host_ssd"}))


def _as_of(rows: pd.DataFrame, rates: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Attach to each row the rates of the latest week at or before its own; weeks before the
    first collection get the first rates, flagged host_backfilled."""
    weeks = sorted(rates["week_of"].unique())
    pick = {w: max((x for x in weeks if x <= w), default=weeks[0])
            for w in rows["week_of"].unique()}
    rows = rows.assign(rate_week=rows["week_of"].map(pick),
                       host_backfilled=rows["host_backfilled"] | (rows["week_of"] < weeks[0]))
    return (rows.merge(rates.rename(columns={"week_of": "rate_week"}), on=["rate_week", *keys],
                       how="inner").drop(columns="rate_week"))


def class_prices(history: pd.DataFrame, general: pd.DataFrame) -> pd.DataFrame:
    """All-in per-GPU price of every class machine, per week, region and price type.

    `history` is the weekly GPU history (common.load_history), `general` the weekly general
    prices (common.load_general)."""
    hist = history[history["price_type"].isin(PRICE_TYPES)]
    hist = hist[~spot_at_par(hist)]  # Azure spot meters listed at the pay-as-you-go price
    host, ssd = _host_rates(general), _ssd_rates(general)
    parts = []
    for cls in CLASSES:
        for provider, m in cls.machines.items():
            d = hist[(hist["provider"] == provider) & hist["price_type"].isin(m.sold)]
            if provider != "GCP":
                d = d[d["sku"] == m.name]
                if d.empty:
                    continue
                parts.append(pd.DataFrame({
                    "week_of": d["week_of"], "class_id": cls.id, "provider": provider,
                    "region": d["region"], "price_type": d["price_type"], "machine": m.name,
                    "gpus": m.gpus, "gpu_part": d["price_usd_hour"] / m.gpus,
                    "host_part": 0.0, "host_backfilled": False}))
                continue
            twin = d["sku"].map(lambda s: ondemand_sku("GCP", s)).astype(str)
            d = d[twin.str.contains(m.gpu_sku, regex=True)]
            if "machine" in d.columns:  # only where the region has this machine (common.audited)
                d = d[d["machine"] == m.family]
            if d.empty:
                continue
            # A region can sit under two pricing locations; keep its cheaper GPU price.
            d = (d.groupby(["week_of", "region", "price_type"], as_index=False)
                  ["price_usd_hour"].min())
            d = d.assign(host_part=0.0, host_backfilled=False)
            # A reservation is billed at the on-demand rates, host included.
            d["rate_type"] = d["price_type"].replace({"reserved": "ondemand"})
            if m.host is not None:
                if host.empty:
                    continue
                d = _as_of(d.assign(family=m.host), host, ["region", "family", "rate_type"])
                d["host_part"] += (m.vcpus * d["host_cpu"] + m.ram_gib * d["host_ram"]) / m.gpus
            if m.ssd_gib:
                if ssd.empty:
                    continue
                d = _as_of(d, ssd, ["region", "rate_type"])
                d["host_part"] += m.ssd_gib * d["host_ssd"] / HOURS_PER_MONTH / m.gpus
            parts.append(pd.DataFrame({
                "week_of": d["week_of"], "class_id": cls.id, "provider": provider,
                "region": d["region"], "price_type": d["price_type"], "machine": m.name,
                "gpus": m.gpus, "gpu_part": d["price_usd_hour"], "host_part": d["host_part"],
                "host_backfilled": d["host_backfilled"]}))
    if not parts:
        return pd.DataFrame(columns=OUT_COLUMNS)
    out = pd.concat(parts, ignore_index=True)
    out["price_per_gpu"] = out["gpu_part"] + out["host_part"]
    out = out.drop_duplicates(subset=["week_of", "class_id", "provider", "region",
                                      "price_type"])
    return out[OUT_COLUMNS].sort_values(
        ["class_id", "week_of", "provider", "region", "price_type"]).reset_index(drop=True)


def machines_table() -> pd.DataFrame:
    """The reference machines, for a methodology table."""
    rows = []
    for cls in CLASSES:
        for provider, m in cls.machines.items():
            rows.append({"class_id": cls.id, "class": cls.label, "provider": provider,
                         "machine": m.name, "gpus": m.gpus, "gpu": m.gpu, "vcpus": m.vcpus,
                         "ram_gib": m.ram_gib, "ssd_gib": m.ssd_gib, "sold": m.sold,
                         "host_billing": ("included in instance price" if provider != "GCP"
                                          else "included in GPU-slice price" if m.host is None
                                          else f"{m.host} vCPU + RAM rates"
                                               + (" + Local SSD" if m.ssd_gib else ""))})
    return pd.DataFrame(rows)
