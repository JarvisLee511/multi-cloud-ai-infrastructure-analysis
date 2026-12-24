"""Export the data behind the interactive pages as JSON (docs/data/*.json).

The dashboards (index.html, trends.html, cloud.html) render in the browser from these files,
so every number they show is one computed here, by the same functions the tests pin down
(classes, insights, general). Tables are column-oriented, {"cols": [...], "rows": [[...]]},
with missing values as null, which keeps the files small enough to load on a phone.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd

import classes
import general
import i18n
import insights
import labels
import regions
from common import (DOCS_DIR, IMPLAUSIBLE, NO_MACHINE, ON_NO_LIST, RETIRED, audited, compared,
                    latest as latest_by_provider)

DATA_DIR = DOCS_DIR / "data"
PROVIDERS = ["AWS", "Azure", "GCP"]
PRICE_TYPES = ["ondemand", "spot"]          # what the pages let a reader pick
SOLD_AS = ["ondemand", "spot", "reserved"]  # any way a region sells a GPU
GEO = ["city", "country", "continent", "market", "lat", "lon"]


def _cell(v, digits: int):
    if v is None or (not isinstance(v, (str, list, dict)) and pd.isna(v)):
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return round(float(v), digits)
    if isinstance(v, (list, dict)):
        return v
    return str(v)


def table(df: pd.DataFrame, cols: list[str], digits: dict[str, int] | None = None) -> dict:
    """A frame as {"cols", "rows"}; floats rounded per column (6 places unless given)."""
    digits = digits or {}
    rows = [[_cell(v, digits.get(c, 6)) for c, v in zip(cols, rec)]
            for rec in df[cols].itertuples(index=False, name=None)]
    return {"cols": cols, "rows": rows}


def no_machine_note(collected: pd.DataFrame) -> dict:
    """What it does to the week's prices to count only machines that can be started: how many of
    those listed in full regions each cloud loses, how far Google's prices for one GPU reach
    beyond its machines, and which accelerators are missing because no list covers their machine.
    `collected` is audited rows of one week."""
    d = regions.primary(regions.annotate(collected[collected["price_type"].isin(SOLD_AS)]))
    d = d.assign(gone=d["excluded"].isin([NO_MACHINE, RETIRED, ON_NO_LIST]))
    out = {"by_provider": {p: {"listed": int(len(x)), "left_out": int(x["gone"].sum())}
                           for p, x in d.groupby("provider")}, "example": None, "unlisted": {}}
    for p, x in d.groupby("provider"):
        models = (set(x.loc[x["excluded"] == ON_NO_LIST, "gpu_model"])
                  - set(x.loc[~x["gone"], "gpu_model"]))
        if models:
            out["unlisted"][p] = sorted(models)
    g = d[d["provider"] == "GCP"]
    priced = g.groupby("gpu_model")["region"].nunique()
    there = g[~g["gone"]].groupby("gpu_model")["region"].nunique()
    both = pd.DataFrame({"priced": priced, "there": there}).dropna()
    if len(both):
        model = "L4" if "L4" in both.index else (both["priced"] - both["there"]).idxmax()
        out["example"] = {"model": model, "priced": int(both.loc[model, "priced"]),
                          "there": int(both.loc[model, "there"])}
    return out


def gpu_payload(raw: pd.DataFrame, general_df: pd.DataFrame,
                everything: pd.DataFrame | None = None) -> dict:
    """The GPU pages' data. `raw` is the consolidated history; pass its `audited` form as
    `everything` when it is already at hand."""
    everything = audited(raw) if everything is None else everything
    hist = compared(everything)
    latest = latest_by_provider(hist)
    collected = latest_by_provider(everything)
    ann = regions.annotate(latest)
    newest = hist["week_of"].max()
    weeks = latest.groupby("provider")["week_of"].first()

    providers = {}
    for p in PROVIDERS:
        d = ann[ann["provider"] == p]
        if d.empty:
            continue
        providers[p] = {
            "week": weeks[p], "current": bool(weeks[p] == newest),
            "full_regions": int(d.loc[d["region_type"] == regions.PRIMARY, "region"].nunique()),
            "other_zones": int(d.loc[d["region_type"] != regions.PRIMARY, "region"].nunique()),
            "models": int(d["gpu_model"].nunique()), "points": int(len(d)),
        }

    cp = classes.class_prices(hist, general_df)
    cp_latest = insights.latest_primary(cp)
    class_meta = [{
        "id": c.id, "label": c.label, "label_zh": i18n.class_label_zh(c.label), "model": c.model,
        "machines": {p: {"name": m.name, "gpus": m.gpus, "vcpus": m.vcpus,
                         "ram_gib": m.ram_gib, "ssd_gib": m.ssd_gib, "gpu": m.gpu,
                         "sold": list(m.sold)}
                     for p, m in c.machines.items()},
    } for c in classes.CLASSES]

    # Every full region selling GPUs, with what it sells.
    prim = regions.primary(ann)
    sold = prim[prim["price_type"].isin(SOLD_AS)]
    sold = sold.assign(sku=[labels.ondemand_sku(p, s)
                            for p, s in zip(sold["provider"], sold["sku"])])
    stats = sold.groupby(["provider", "region"]).agg(
        skus=("sku", "nunique"), models=("gpu_model", "nunique"),
        model_list=("gpu_model", lambda s: ", ".join(sorted(s.dropna().unique())))).reset_index()
    geo = prim.drop_duplicates(["provider", "region"])[["provider", "region"] + GEO]
    region_rows = geo.merge(stats, on=["provider", "region"], how="left")
    region_rows = region_rows.sort_values(["provider", "region"])

    # Each accelerator's cheapest SKU per region and price type (the provider's own SKUs).
    per_gpu = prim[prim["price_type"].isin(PRICE_TYPES) & (prim["price_usd_per_gpu_hour"] > 0)]
    per_gpu = per_gpu[~labels.spot_at_par(per_gpu)]
    idx = per_gpu.groupby(["gpu_model", "provider", "region", "price_type"])[
        "price_usd_per_gpu_hour"].idxmin()
    model_region = per_gpu.loc[idx, ["gpu_model", "provider", "region", "price_type",
                                     "price_usd_per_gpu_hour", "sku"]]

    spot = insights.spot_pairs(latest)
    spot = regions.primary(regions.annotate(spot))

    index = pd.concat([insights.price_index(hist, m)
                       for m in [None] + insights.INDEX_MODELS], ignore_index=True)

    hp = regions.primary(regions.annotate(cp))
    hp = hp[hp["price_type"].isin(PRICE_TYPES)]
    class_history = (hp.groupby(["week_of", "class_id", "provider", "price_type"])
                       .agg(floor=("price_per_gpu", "min"), median=("price_per_gpu", "median"),
                            regions=("region", "nunique"),
                            backfilled=("host_backfilled", "any"))
                       .reset_index())

    tl = insights.timeline(hist)

    return {
        "built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "newest_week": newest,
        "first_week": hist["week_of"].min(),
        "weeks": int(hist["week_of"].nunique()),
        "history_points": int(len(everything)),    # collected, whether or not compared
        "collected_points": int(len(collected)),
        "latest_points": int(len(latest)),         # compared
        "excluded": int((everything["excluded"] == IMPLAUSIBLE).sum()),
        "no_machine": no_machine_note(collected),
        "at_par": insights.at_par_skus(latest),
        "providers": providers,
        "classes": class_meta,
        "regions": table(region_rows, ["provider", "region"] + GEO
                         + ["skus", "models", "model_list"], {"lat": 3, "lon": 3}),
        "class_prices": table(cp_latest, ["class_id", "provider", "region", "price_type",
                                          "price_per_gpu", "gpu_part", "host_part"],
                              {"price_per_gpu": 4, "gpu_part": 4, "host_part": 4}),
        "model_region": table(model_region, ["gpu_model", "provider", "region", "price_type",
                                             "price_usd_per_gpu_hour", "sku"],
                              {"price_usd_per_gpu_hour": 4}),
        "spot": table(spot, ["provider", "gpu_model", "region", "sku", "price_usd_hour_od",
                             "price_usd_hour_sp", "discount"],
                      {"price_usd_hour_od": 4, "price_usd_hour_sp": 4, "discount": 4}),
        "index": table(index, ["model", "provider", "price_type", "week_of", "index",
                               "naive_index", "matched", "changed", "items"],
                       {"index": 3, "naive_index": 3}),
        "class_history": table(class_history, ["week_of", "class_id", "provider", "price_type",
                                               "floor", "median", "regions", "backfilled"],
                               {"floor": 4, "median": 4}),
        "timeline": table(tl, ["week_of", "provider", "kind", "subject"]),
        # Chinese names of continents, countries and markets, for this file and cloud.json.
        "geo_zh": i18n.GEO_ZH,
    }


def cloud_payload(general_df: pd.DataFrame) -> dict:
    lat = general.latest_general(general_df)
    if lat.empty:
        return {"rows": table(pd.DataFrame(columns=["provider"]), ["provider"])}
    rt = general.region_table(general_df)
    st = general.tiers(lat, "storage")[["provider", "region", "tiers"]]
    eg = general.egress_tiers(lat)[["provider", "region", "tiers"]]
    rows = (rt.merge(st.rename(columns={"tiers": "storage_tiers"}), on=["provider", "region"],
                     how="left")
              .merge(eg.rename(columns={"tiers": "egress_tiers"}), on=["provider", "region"],
                     how="left")
              .sort_values(["provider", "region"]))
    weeks = lat.groupby("provider")["week_of"].first()
    return {
        "weeks": {p: weeks[p] for p in PROVIDERS if p in weeks},
        "vm_names": general.VM_NAMES,
        "free_egress_gb": general.FREE_EGRESS_GB,
        "hours_per_month": general.HOURS_PER_MONTH,
        "rows": table(rows, ["provider", "region"] + GEO
                      + ["vm_ondemand", "vm_spot", "usd_per_gb_month", "storage_tiers",
                         "egress_tiers"], {"lat": 3, "lon": 3}),
    }


def export(raw_history: pd.DataFrame, general_df: pd.DataFrame,
           everything: pd.DataFrame | None = None) -> dict:
    """Write docs/data/gpu.json and docs/data/cloud.json; return the GPU payload."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    gpu = gpu_payload(raw_history, general_df, everything)
    cloud = cloud_payload(general_df)
    for name, payload in (("gpu", gpu), ("cloud", cloud)):
        path = DATA_DIR / f"{name}.json"
        path.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False),
                        encoding="utf-8")
        print(f"data -> {path.relative_to(DOCS_DIR.parent)} ({path.stat().st_size / 1024:,.0f} KB)")
    return gpu


if __name__ == "__main__":
    from common import consolidate, load_general
    export(consolidate(), load_general())
