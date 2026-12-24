"""Price-type and accelerator labels, derived from SKU text instead of trusted upstream.

`normalise()` runs every time the history is consolidated, so a fix here applies to every
saved snapshot without editing the raw files in data/pricing_history/. Each rule exists
because a real snapshot got it wrong:

* Google sells GPUs through its Dynamic Workload Scheduler (DWS) as well as on demand. DWS
  SKUs ("... attached to DWS Defined Duration VMs", "DWS Calendar Mode ...") report usageType
  "OnDemand" in the billing catalog, but they are capacity you queue for or book for a fixed
  window, at a discount. From 2026-06-10 to 2026-11-02 the tracker counted them as on-demand,
  which made Google look like the cheapest cloud for H100, H200 and B200.
* A few B200 SKUs say "Spot Preemptible" in the description while reporting usageType
  "OnDemand".
* Google also files an "OnDemand" rate for machines it does not sell on demand: its B200, H200,
  GB200 and GB300 machines start only at Spot, through DWS or against a reservation. That rate
  is what reserved capacity is billed at, so it is kept apart as "reserved". Until 2026-12-23
  the pages showed Google's B200 and H200 as on-demand offers.
* A listed price is not always a machine someone can start. Google prices a GPU in every region
  under a pricing location; Azure's list has GPU sizes in regions where Microsoft's own
  availability table has none, and both Azure and AWS still price machines they have withdrawn.
  `offered_as` checks every price against the list of machines each region had that week
  (fetch_machines.py), and `retired` against Microsoft's retirement dates.
* The A100 comes with 40 or 80 GB of memory, at different prices. Google's SKU text says which;
  AWS and Azure name the machine, so theirs are told apart by instance. Until 2026-12-24 both
  AWS and Azure sizes were filed as "A100", beside a Google that listed the two separately.
* The Vantage AWS dataset reported Trainium instances as "AWS Inferentia", then as an empty
  model, and from 2026-07-13 as GPU = 0 (so they dropped out of the tracker). AWS's own chips
  are therefore identified from the instance family, with the chip count per size below. The
  Trainium3 family was not on that list, so it went uncollected until 2026-12-24; the AWS fetch
  now warns about any accelerated family it cannot count.
* Vantage renamed the g7e accelerator from "NVIDIA GB202" to "NVIDIA RTX PRO 6000 Blackwell"
  on 2026-08-10; both map to one model so the series does not break.
"""
from __future__ import annotations

import re

import pandas as pd

import regions

PRICE_TYPES = ("ondemand", "spot", "reserved", "dws_duration", "dws_calendar")

# --------------------------------------------------------------------------- Google Cloud

# "Unreserved on-demand capacity isn't available for A5X, A4X Max, A4X, A4, and A3 Ultra machine
# types, or for A3 High machine types that have fewer than eight GPUs."
# https://docs.cloud.google.com/compute/docs/gpus, checked 2026-12-23. The first five are told
# apart by their GPU SKU here (A3 Ultra is the only machine with H200s); the small A3 High sizes
# share a GPU SKU with the eight-GPU machine, so classes.py leaves those out by machine.
_GCP_RESERVATION_ONLY = re.compile(r"^(A5X|A4X Max|A4X|A4) |^H200 141GB ")


def gcp_price_type(description: str, usage_type: str | None) -> str | None:
    """Price type of a Google GPU SKU. None = not a price this tracker keeps."""
    text = description or ""
    if "Spot Preemptible" in text or usage_type == "Preemptible":
        return "spot"
    if "DWS Calendar" in text:
        return "dws_calendar"
    if "DWS" in text:
        return "dws_duration"
    if usage_type == "OnDemand":
        return "reserved" if _GCP_RESERVATION_ONLY.search(text) else "ondemand"
    return None  # commitments and anything else


# Google files a spot price under its own SKU text ("Nvidia L4 GPU attached to Spot
# Preemptible VMs running in X", "Spot Preemptible A4 Nvidia B200 ..."), so matching spot to
# on-demand by SKU found no Google pairs and the spot-discount chart silently left Google out
# until 2026-12.
_GCP_SPOT_TEXT = re.compile(r"^Spot Preemptible |attached to Spot Preemptible VMs ")


def ondemand_sku(provider: str, sku: str) -> str:
    """The SKU under which the on-demand twin of a price is filed. AWS and Azure use one
    name for both price types."""
    if provider == "GCP":
        return _GCP_SPOT_TEXT.sub("", sku or "")
    return sku


# GPU SKU text -> the machine families (or N1 plus an attached GPU) that carry that GPU, in the
# names fetch_machines.py uses. First match wins: the longer names must come before the shorter
# ones they contain. A3 Edge is the eight-GPU A3 High with a slower network; Toronto has only
# that one.
GCP_MACHINES = [
    (re.compile(r"GB300"), ("a4x-maxgpu",)),
    (re.compile(r"GB200"), ("a4x-highgpu",)),
    (re.compile(r"B200"), ("a4-highgpu",)),
    (re.compile(r"H200"), ("a3-ultragpu",)),
    (re.compile(r"H100.* (Mega|Plus) "), ("a3-megagpu",)),
    (re.compile(r"H100"), ("a3-highgpu", "a3-edgegpu")),
    (re.compile(r"A100 80GB"), ("a2-ultragpu",)),
    (re.compile(r"A100"), ("a2-highgpu", "a2-megagpu")),
    (re.compile(r"RTX 6000 96GB|RTX PRO 6000"), ("g4-standard",)),
    (re.compile(r"\bL4\b"), ("g2-standard",)),
    (re.compile(r"\bT4\b"), ("n1 + T4",)),
    (re.compile(r"\bV100\b"), ("n1 + V100",)),
    (re.compile(r"\bP100\b"), ("n1 + P100",)),
    (re.compile(r"\bP4\b"), ("n1 + P4",)),
    (re.compile(r"\bK80\b"), ("n1 + K80",)),
]


# Machines Google has withdrawn (the P100 lost support on 2026-09-15). Their prices stay listed.
GCP_WITHDRAWN = {"n1 + K80", "n1 + P100"}
# Its GB200 and GB300 machines (A4X, A4X Max), which neither public catalog of Google's machine
# types carries: see `on_no_list`.
GCP_UNLISTED = {"a4x-highgpu", "a4x-maxgpu"}


def gcp_machines(sku: str) -> tuple[str, ...]:
    """The machine families that carry the GPU a Google SKU prices."""
    return next((families for pattern, families in GCP_MACHINES if pattern.search(sku or "")), ())


# --------------------------------------------------------------------------- AWS

# AWS's own accelerators: model name and chips per instance size (AWS's accelerated computing
# specifications, docs.aws.amazon.com/ec2/latest/instancetypes/ac.html, checked 2026-12-23). They
# have no row yet for trn3.3xlarge, which is priced at exactly 1/16 of the 16-chip size.
AWS_CUSTOM_SILICON = {
    "inf1": ("Inferentia", {"xlarge": 1, "2xlarge": 1, "6xlarge": 4, "24xlarge": 16}),
    "inf2": ("Inferentia2", {"xlarge": 1, "8xlarge": 1, "24xlarge": 6, "48xlarge": 12}),
    "trn1": ("Trainium", {"2xlarge": 1, "32xlarge": 16}),
    "trn1n": ("Trainium", {"32xlarge": 16}),
    "trn2": ("Trainium2", {"3xlarge": 1, "48xlarge": 16}),
    "trn3": ("Trainium3", {"3xlarge": 1, "48xlarge": 16}),
}

# Instance families with an accelerator, by name: p5, g6f, gr6, trn1n, dl2q.
AWS_GPU_FAMILY = re.compile(r"^(?:dl|gr?|inf|p|trn)\d")

# Order matters: first match wins (newest / most specific first). GB300 must precede B300,
# which it contains.
AWS_MODEL_PATTERNS = [
    (re.compile(r"Rubin", re.I), "Rubin"),
    (re.compile(r"GB300", re.I), "GB300"),
    (re.compile(r"GB200", re.I), "GB200"),
    (re.compile(r"B300", re.I), "B300"),
    (re.compile(r"B200", re.I), "B200"),
    (re.compile(r"H200", re.I), "H200"),
    (re.compile(r"H100", re.I), "H100"),
    (re.compile(r"A100", re.I), "A100"),
    (re.compile(r"RTX PRO 6000|GB202", re.I), "RTX PRO 6000"),
    (re.compile(r"RTX PRO 4500", re.I), "RTX PRO 4500"),
    (re.compile(r"L40S", re.I), "L40S"),
    (re.compile(r"\bL4\b", re.I), "L4"),
    (re.compile(r"A10G", re.I), "A10G"),
    (re.compile(r"T4G", re.I), "T4G"),
    (re.compile(r"\bT4\b", re.I), "T4"),
    (re.compile(r"V100", re.I), "V100"),
    (re.compile(r"K80", re.I), "K80"),
    (re.compile(r"M60", re.I), "M60"),
    (re.compile(r"K520", re.I), "K520"),
    (re.compile(r"V520", re.I), "V520"),
    (re.compile(r"Gaudi", re.I), "Gaudi"),
    (re.compile(r"Qualcomm AI 100", re.I), "Qualcomm AI 100"),
]

# Families in AWS's price list that neither the EC2 API nor AWS's page of instance types by Region
# offers in any commercial region (checked 2026-12-23). G4ad closed to new launches on 2026-09-01.
AWS_WITHDRAWN = {"dl1", "g2", "g3", "g3s", "g4ad", "p2", "p3"}

# Families whose name says more than Vantage's model: it calls both of AWS's A100 machines
# "NVIDIA A100" (p4de is the one with 80 GB per GPU) and the GB200 machine "NVIDIA B200".
AWS_FAMILY_FIRST = {"p4de": "A100-80GB", "p6e-gb200": "GB200"}

# When Vantage leaves the model empty, the instance family still says what it is.
AWS_FAMILY_MODEL = {"g7e": "RTX PRO 6000", "g7": "RTX PRO 4500", "p6-b300": "B300"}


def _family_size(instance_type: str) -> tuple[str, str]:
    family, _, size = (instance_type or "").partition(".")
    return family, size


def aws_accelerators(instance_type: str) -> float | None:
    """Chip count for AWS's own accelerators (Vantage reports them as GPU = 0)."""
    family, size = _family_size(instance_type)
    if family in AWS_CUSTOM_SILICON:
        return AWS_CUSTOM_SILICON[family][1].get(size)
    return None


def aws_model(instance_type: str, raw_model: str | None) -> str:
    family, _ = _family_size(instance_type)
    if family in AWS_CUSTOM_SILICON:
        return AWS_CUSTOM_SILICON[family][0]
    if family in AWS_FAMILY_FIRST:
        return AWS_FAMILY_FIRST[family]
    for pattern, model in AWS_MODEL_PATTERNS:
        if pattern.search(raw_model or ""):
            return model
    if family in AWS_FAMILY_MODEL:
        return AWS_FAMILY_MODEL[family]
    raw = (raw_model or "").strip()
    return raw if raw and raw.lower() != "unknown" else "unknown"


# --------------------------------------------------------------------------- Azure

# GPUs per VM. Fractional values = partitioned GPUs (NVads A10 v5 sells 1/6 of an A10).
# SKUs not listed (e.g. NC A10 v4, NGads V620, ND40s_v2) keep an unknown count and stay out
# of per-GPU comparisons rather than being guessed.
AZURE_GPU_COUNT = {
    # A100
    "Standard_NC24ads_A100_v4": 1, "Standard_NC48ads_A100_v4": 2,
    "Standard_NC96ads_A100_v4": 4, "Standard_ND96asr_v4": 8,
    "Standard_ND96asr_A100_v4": 8,  # same 96-vCPU, 8-GPU size, alternate name
    "Standard_ND96amsr_A100_v4": 8, "Standard_ND96ams_A100_v4": 8,
    # H100 (ND96 variants are the same 8-GPU size with/without InfiniBand or flex billing)
    "Standard_NC40ads_H100_v5": 1, "Standard_NC80adis_H100_v5": 2,
    "Standard_NCC40ads_H100_v5": 1,
    "Standard_ND96isr_H100_v5": 8, "Standard_ND96is_H100_v5": 8,
    "Standard_ND96isrf_H100_v5": 8, "Standard_ND96isf_H100_v5": 8,
    "Standard_ND96is_flex_H100_v5": 8, "Standard_ND96is_noIB_H100_v5": 8,
    # H200, GB200, MI300X
    "Standard_ND96isr_H200_v5": 8, "Standard_ND96is_H200_v5": 8,
    "Standard_ND96isrf_H200_v5": 8,
    "Standard_ND128isr_NDR_GB200_v6": 4, "Standard_ND128isrf_NDR_GB200_v6": 4,
    "Standard_ND96isr_MI300X_v5": 8, "Standard_ND96is_MI300X_v5": 8,
    # T4, V100
    "Standard_NC4as_T4_v3": 1, "Standard_NC8as_T4_v3": 1,
    "Standard_NC16as_T4_v3": 1, "Standard_NC64as_T4_v3": 4,
    "Standard_NC6s_v3": 1, "Standard_NC12s_v3": 2, "Standard_NC24s_v3": 4,
    "Standard_NC24rs_v3": 4, "Standard_ND40rs_v2": 8,
    # A10 (partitioned)
    "Standard_NV6ads_A10_v5": 1 / 6, "Standard_NV12ads_A10_v5": 1 / 3,
    "Standard_NV18ads_A10_v5": 1 / 2, "Standard_NV36ads_A10_v5": 1,
    "Standard_NV36adms_A10_v5": 1, "Standard_NV72ads_A10_v5": 2,
    # Radeon PRO V710 (partitioned; Microsoft Learn size table updated 2026-11-20)
    "Standard_NV4ads_V710_v5": 1 / 6, "Standard_NV8ads_V710_v5": 1 / 3,
    "Standard_NV12ads_V710_v5": 1 / 2, "Standard_NV24ads_V710_v5": 1,
    "Standard_NV28adms_V710_v5": 1,
    # legacy: M60 (NVv3 and promo NV), MI25 (NVv4, partitioned), K80 (promo NC)
    "Standard_NV12s_v3": 1, "Standard_NV24s_v3": 2, "Standard_NV48s_v3": 4,
    "Standard_NV6_Promo": 1, "Standard_NV12_Promo": 2, "Standard_NV24_Promo": 4,
    "Standard_NV4as_v4": 1 / 8, "Standard_NV8as_v4": 1 / 4,
    "Standard_NV16as_v4": 1 / 2, "Standard_NV32as_v4": 1,
    "Standard_NC6_Promo": 1, "Standard_NC12_Promo": 2,
    "Standard_NC24_Promo": 4, "Standard_NC24r_Promo": 4,
    # RTX PRO 6000 Blackwell Server Edition (NC_RTXPRO6000BSE_v6, Microsoft Learn size table
    # updated 2026-07-28). Sizes the API lists but that table does not (NC16lds, NC32ds,
    # NC64ds, ...) keep an unknown count.
    "Standard_NC36ds_xl_RTXPRO6000BSE_v6": 1 / 4, "Standard_NC72ds_xl_RTXPRO6000BSE_v6": 1 / 2,
    "Standard_NC144ds_xl_RTXPRO6000BSE_v6": 1, "Standard_NC288ds_xl_RTXPRO6000BSE_v6": 2,
    "Standard_NC24lds_xl_RTXPRO6000BSE_v6": 1 / 4, "Standard_NC36lds_xl_RTXPRO6000BSE_v6": 1 / 4,
    "Standard_NC72lds_xl_RTXPRO6000BSE_v6": 1 / 2, "Standard_NC144lds_xl_RTXPRO6000BSE_v6": 1,
    "Standard_NC288lds_xl_RTXPRO6000BSE_v6": 2,
}

# Azure's A100 sizes with 80 GB per GPU: the NC A100 v4 series and the NDm ("m" for memory)
# sizes of ND A100 v4. The other ND96 sizes have the 40 GB GPU.
AZURE_A100_80GB = {
    "Standard_NC24ads_A100_v4", "Standard_NC48ads_A100_v4", "Standard_NC96ads_A100_v4",
    "Standard_ND96amsr_A100_v4", "Standard_ND96ams_A100_v4"}

# VM size -> the series Microsoft's "Product Availability by Region" table lists it under, in the
# table's own spelling.
AZURE_SERIES = [(re.compile(rf"^Standard_{size}$"), series) for size, series in [
    (r"NC\d+as_T4_v3", "NCas T4 v3-Series"),
    (r"NC\d+r?s_v3", "NCv3-Series"),
    (r"NC\d+ads_A100_v4", "NCads A100 v4-Series"),
    (r"NC\d+ad(?:s|is)_H100_v5", "NCadsH100_v5-series"),
    (r"NCC\d+ads_H100_v5", "NCCadsH100_v5-series"),
    (r"NC\d+ds_xl_RTXPRO6000BSE_v6", "Standard NCds xl RTXPRO6000BSE v6 - Series"),
    (r"NC\d+lds_xl_RTXPRO6000BSE_v6", "Standard NClds xl RTXPRO6000BSE v6 - Series"),
    (r"ND40rs_v2", "NDv2-Series"),
    (r"ND96asr_(?:A100_)?v4", "NDasr A100 v4-Series"),
    (r"ND96amsr?_A100_v4", "NDamsr A100 v4-Series"),
    (r"ND96is\w*_H100_v5", "NDsr H100 v5-Series"),
    (r"ND96is\w*_H200_v5", "NDsr H200 v5-Series"),
    (r"ND96is\w*_MI300X_v5", "NDsr MI300X v5-Series"),
    (r"NG\d+adm?s_V620(?:_v1)?", "NGads_V620_v1-series"),
    (r"NV\d+s_v3", "NVv3-Series"),
    (r"NV\d+as_v4", "NVv4-Series"),
    (r"NV\d+adm?s_A10_v5", "NVadsA10_v5-series"),
    (r"NV\d+adm?s_V710_v5", "NVads_V710_v5-series"),
]]
# Sizes in the price list whose series has no row in the table, today or in any of its five
# archived copies since May 2026. The promo sizes belong to the NC and NV series Microsoft
# retired in 2023, and ND40s_v2 was a preview that ND40rs_v2 replaced (Microsoft's NDv2 page).
# The GB200 and NC A10 v4 machines are simply not there: see `on_no_list`.
AZURE_WITHDRAWN = re.compile(r"_Promo$|_ND40s_v2$")
AZURE_UNLISTED = re.compile(r"_GB200_v6$|_A10_v4$")

# The table keeps a retired series as "Closing Down", so its last day comes from Microsoft's
# retirement notices (learn.microsoft.com, virtual-machines/sizes/lifecycle/retirement, read
# 2026-12-23): the date everywhere, then the regions with a later one. "Any remaining VMs will be
# set to a deallocated state" after it, and no new one can be made.
AZURE_RETIRED = {
    "NCv3-Series": ("2025-09-30", {"usgovvirginia": "2026-12-31", "usgovarizona": "2026-12-31",
                                   "jioindiawest": "2027-06-30"}),
    "NVv3-Series": ("2026-09-30", {"uaenorth": "2027-01-31"}),
    "NVv4-Series": ("2026-09-30", {}),
}


def azure_series(size: str) -> str | None:
    return next((series for pattern, series in AZURE_SERIES if pattern.match(size or "")), None)


# Models whose per-GPU price headlines the report: a missing GPU count here is a bug.
FRONTIER_MODELS = {"GB300", "GB200", "B300", "B200", "H200", "H100", "MI300X", "A100-80GB",
                   "A100"}


# --------------------------------------------------------------------------- what can be started


def on_no_list(provider: str, sku: str) -> bool:
    """A machine its cloud offers and no list covers (checked 2026-12-23). Nothing public says
    which regions have it, so its prices are kept and not compared, and the page says so."""
    if provider == "GCP":
        carriers = gcp_machines(sku)
        return bool(carriers) and set(carriers) <= GCP_UNLISTED
    return provider == "Azure" and bool(AZURE_UNLISTED.search(sku or ""))


def machine_names(provider: str, sku: str) -> tuple[str, ...]:
    """The machines a SKU prices, as the provider's list of machines names them."""
    if provider == "GCP":
        return gcp_machines(sku)
    if provider == "AWS":
        return (_family_size(sku)[0],)
    series = azure_series(sku)
    return (series,) if series else ()


def offered_as(df: pd.DataFrame, machines: pd.DataFrame) -> pd.Series:
    """What a buyer would start to pay each price, or None when nothing in that region would.

    `machines` holds the weekly lists (common.load_machines); a week without its own list uses
    the latest one before it, or the first. At Google the answer is the first machine family
    carrying the GPU that the region had; AWS and Azure prices are named after the machine, so
    theirs is the SKU itself. The AWS and Azure lists cover full regions, so prices in Local
    Zones, edge zones and government clouds, which no page compares, are not checked.

    `df` needs the week_of column (common.weekly)."""
    out = df["sku"].astype(object).copy()
    places = regions.annotate(df[["provider", "region"]].drop_duplicates())
    full = set(places.loc[places["region_type"] == regions.PRIMARY, ["provider", "region"]]
                     .itertuples(index=False, name=None))
    for provider, d in df.groupby("provider"):
        if provider != "GCP":
            d = d[[(provider, region) in full for region in d["region"]]]
        if d.empty:
            continue
        known = machines[machines["provider"] == provider]
        if known.empty:
            raise FileNotFoundError(f"no list of {provider} machines by region in data/"
                                    "machine_history: run python pricing_tracker/"
                                    "fetch_machines.py --backfill")
        sizes = known["sizes"] if "sizes" in known else pd.Series(None, known.index, dtype=object)
        lists: dict[str, dict] = {}
        for week, region, name, offered in zip(known["week_of"], known["region"],
                                               known["machine"], sizes):
            lists.setdefault(week, {})[region, name] = (
                set(offered.split()) if isinstance(offered, str) else None)  # None: any size
        weeks = sorted(lists)
        in_force = {w: lists[max((x for x in weeks if x <= w), default=weeks[0])]
                    for w in d["week_of"].unique()}
        names = {sku: machine_names(provider, sku) for sku in d["sku"].unique()}

        def found(sku: str, region: str, there: dict) -> str | None:
            for name in names[sku]:
                if (region, name) in there:
                    offered = there[region, name]
                    if offered is None or _family_size(sku)[1] in offered:
                        return name if provider == "GCP" else sku
            return None

        out.loc[d.index] = [found(sku, region, in_force[week]) for sku, region, week
                            in zip(d["sku"], d["region"], d["week_of"])]
    return out


def retired(df: pd.DataFrame) -> pd.Series:
    """Azure prices for a series Microsoft had already retired on the day they were collected."""
    flag = pd.Series(False, index=df.index)
    azure = df[df["provider"] == "Azure"]
    if azure.empty:
        return flag
    ends = {size: AZURE_RETIRED.get(azure_series(size)) for size in azure["sku"].unique()}
    flag.loc[azure.index] = [
        ends[size] is not None and day > ends[size][1].get(region, ends[size][0])
        for size, region, day in zip(azure["sku"], azure["region"], azure["snapshot_date"])]
    return flag


# --------------------------------------------------------------------------- all providers


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Re-derive price types, model names and GPU counts from the stored SKU text."""
    out = df.copy()

    gcp = out["provider"] == "GCP"
    if gcp.any():
        # The stored label came from usageType (OnDemand -> ondemand, Preemptible -> spot).
        usage = out.loc[gcp, "price_type"].map({"spot": "Preemptible"}).fillna("OnDemand")
        out.loc[gcp, "price_type"] = [
            gcp_price_type(desc, u) for desc, u in zip(out.loc[gcp, "sku"], usage)]

    aws = out["provider"] == "AWS"
    if aws.any():
        out.loc[aws, "gpu_model"] = [
            aws_model(sku, model)
            for sku, model in zip(out.loc[aws, "sku"], out.loc[aws, "gpu_model"])]

    azure = out["provider"] == "Azure"
    if azure.any():
        known = out.loc[azure, "sku"].map(AZURE_GPU_COUNT)
        out.loc[azure, "gpu_count"] = out.loc[azure, "gpu_count"].fillna(known)
        out.loc[azure & out["sku"].isin(AZURE_A100_80GB), "gpu_model"] = "A100-80GB"
        # The V100 preview size was filed with the P40s of the first ND series until 2026-12-24.
        out.loc[azure & (out["sku"] == "Standard_ND40s_v2"), "gpu_model"] = "V100"

    out["gpu_count"] = pd.to_numeric(out["gpu_count"], errors="coerce")
    out["price_usd_per_gpu_hour"] = out["price_usd_hour"] / out["gpu_count"]
    return out.loc[out["price_type"].notna()].reset_index(drop=True)


def spot_at_par(df: pd.DataFrame, tolerance: float = 0.001) -> pd.Series:
    """Azure spot rows listed at (or above) the pay-as-you-go price of the same VM, region and
    snapshot.

    Azure has listed Spot meters for ND96isr_H200_v5 and ND128isr_NDR_GB200_v6 at exactly the
    pay-as-you-go price in every region since the tracker began (2026-06): a placeholder, not
    a discount. Counting them as spot prices would drag Azure's spot discount toward zero, so
    spot comparisons leave them out and say so. AWS and Google spot prices are market prices
    that can genuinely reach the on-demand cap (AWS does, in a region or two a week), so theirs
    stay in."""
    az = df[df["provider"] == "Azure"]
    od = (az[az["price_type"] == "ondemand"]
          .groupby(["snapshot_date", "region", "sku"])["price_usd_hour"].min().rename("_od"))
    twin = az.join(od, on=["snapshot_date", "region", "sku"])["_od"]
    flag = ((az["price_type"] == "spot") & twin.notna()
            & (az["price_usd_hour"] >= twin * (1 - tolerance)))
    return flag.reindex(df.index, fill_value=False)


def implausible(df: pd.DataFrame, min_ratio: float = 0.05, min_group: int = 5) -> pd.Series:
    """Rows whose per-GPU price is under 5% of the same week's median for that provider,
    model and price type. Azure published $0.0005-$0.06 per GPU-hour for A10s in ukwest and
    T4s in spaincentral from 2026-08-03 to 2026-08-17; genuine spot prices sit at 12-19%."""
    price = df["price_usd_per_gpu_hour"]
    keys = [df["snapshot_date"], df["provider"], df["gpu_model"], df["price_type"]]
    grouped = price.groupby(keys)
    median = grouped.transform("median")
    size = grouped.transform("count")
    return price.notna() & (size >= min_group) & (price < min_ratio * median)
