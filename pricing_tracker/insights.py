"""Derived views behind the pages: the market comparison, regional premiums, spot discounts,
the chained price index and the launch timeline.

Pure functions of the weekly history (common.load_history) and the like-for-like class prices
(classes.class_prices), so the page builders and the JSON export compute every number the
same way.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import labels
import regions
from common import latest

INDEX_MODELS = ["H100", "H200", "B200", "A100-80GB", "A100", "L4", "T4"]
LAUNCH_MODELS = {"GB300", "GB200", "B300", "B200", "H200", "H100", "MI300X", "RTX PRO 6000"}

# Accelerators that were already on sale when the tracker first learned to read them, and the
# week it did. Their first appearance starts the count; it is not a launch. Trainium2 has been
# on sale since December 2024, but the AWS dataset gives AWS's own chips no GPU count, so it was
# unseen until labels.py counted them by instance family. The others were missing from the
# fetchers' lists until 2026-12-24 (the V710 was added after that day's Azure run).
#
# UNDATED: machines on no list yet (labels.on_no_list). The week a list first carries one is not the
# week it arrived; put that week here when it happens, and what follows it is dated.
UNDATED = "9999-12-31"
COUNTED_FROM = {
    ("AWS", "Trainium2"): "2026-11-09",
    ("AWS", "Trainium3"): "2026-12-21",
    ("Azure", "RTX PRO 6000"): "2026-12-21",
    ("Azure", "V710"): "2026-12-28",
    ("GCP", "RTX PRO 6000"): "2026-12-21",
    ("Azure", "GB200"): UNDATED,
    ("GCP", "GB200"): UNDATED,
    ("GCP", "GB300"): UNDATED,
}

# Whether a price counts depends on the list of machines each region had (fetch_machines.py).
# Azure's is saved weekly from this week on; before it there are five archived copies, 5 to 15
# weeks apart. What such a copy adds happened at some point in between, so Azure's regions as of
# this week are its starting inventory, and only what comes later is dated.
REGIONS_DATED_FROM = {"Azure": "2026-12-21"}


# --------------------------------------------------------------------------- like for like


def latest_primary(class_prices: pd.DataFrame) -> pd.DataFrame:
    """Each provider's latest week of class prices, full regions only, with geography."""
    if class_prices.empty:
        return class_prices.assign(market=pd.Series(dtype=str))
    return regions.primary(regions.annotate(latest(class_prices))).reset_index(drop=True)


def market_table(cp: pd.DataFrame, price_type: str = "ondemand") -> pd.DataFrame:
    """One row per (class, market, provider): the provider's cheapest region in that market.

    `cp` is latest_primary() output. A market is a country, with the US split in three."""
    d = cp[(cp["price_type"] == price_type) & cp["market"].notna() & (cp["market"] != "")]
    if d.empty:
        return pd.DataFrame(columns=["class_id", "market", "continent", "provider", "region",
                                     "city", "price_per_gpu", "regions"])
    idx = d.groupby(["class_id", "market", "provider"])["price_per_gpu"].idxmin()
    best = d.loc[idx, ["class_id", "market", "continent", "provider", "region", "city",
                       "price_per_gpu"]]
    n = (d.groupby(["class_id", "market", "provider"])["region"].nunique()
          .rename("regions").reset_index())
    return best.merge(n, on=["class_id", "market", "provider"]).reset_index(drop=True)


def market_summary(table: pd.DataFrame) -> pd.DataFrame:
    """Per (class, market): how many providers sell it there, who is cheapest, and the gap
    between the cheapest and dearest provider floors."""
    if table.empty:
        return pd.DataFrame(columns=["class_id", "market", "providers", "cheapest",
                                     "cheapest_price", "spread_pct"])
    g = table.groupby(["class_id", "market"])
    out = g.agg(providers=("provider", "nunique"), lo=("price_per_gpu", "min"),
                hi=("price_per_gpu", "max")).reset_index()
    cheapest = table.loc[g["price_per_gpu"].idxmin(), ["class_id", "market", "provider"]]
    out = out.merge(cheapest.rename(columns={"provider": "cheapest"}), on=["class_id", "market"])
    out["spread_pct"] = np.where(out["providers"] > 1, (out["hi"] / out["lo"] - 1) * 100, np.nan)
    return out.rename(columns={"lo": "cheapest_price"}).drop(columns="hi")


def regional_premium(cp: pd.DataFrame, price_type: str = "ondemand") -> pd.DataFrame:
    """Each region's price against the same provider's cheapest full region for that class:
    what you pay for running somewhere other than the provider's cheapest place."""
    d = cp[cp["price_type"] == price_type].copy()
    if d.empty:
        return d.assign(floor=pd.Series(dtype=float), premium_pct=pd.Series(dtype=float))
    d["floor"] = d.groupby(["class_id", "provider"])["price_per_gpu"].transform("min")
    d["premium_pct"] = (d["price_per_gpu"] / d["floor"] - 1) * 100
    return d.reset_index(drop=True)


# --------------------------------------------------------------------------- spot


def spot_pairs(df: pd.DataFrame) -> pd.DataFrame:
    """Spot prices paired with their on-demand twin (same snapshot, region and machine),
    with the discount. Google's spot SKUs are paired through labels.ondemand_sku, and Azure
    spot meters listed at the pay-as-you-go price (labels.spot_at_par) are left out."""
    d = df[df["price_type"].isin(["ondemand", "spot"]) & (df["price_usd_hour"] > 0)]
    d = d[~labels.spot_at_par(d)]
    key = d["sku"].where(d["provider"] != "GCP", d["sku"].map(lambda s: labels.ondemand_sku("GCP", s)))
    d = d.assign(twin=key)
    on = ["week_of", "provider", "region", "twin", "gpu_model"]
    od = d[d["price_type"] == "ondemand"][on + ["price_usd_hour", "price_usd_per_gpu_hour"]]
    sp = d[d["price_type"] == "spot"][on + ["price_usd_hour"]]
    pair = od.merge(sp, on=on, suffixes=("_od", "_sp"))
    pair["discount"] = 1 - pair["price_usd_hour_sp"] / pair["price_usd_hour_od"]
    return pair.rename(columns={"twin": "sku"})


def at_par_skus(df: pd.DataFrame) -> list[str]:
    """Azure VM sizes whose spot meter is listed at the pay-as-you-go price (methodology)."""
    return sorted(df.loc[labels.spot_at_par(df), "sku"].unique())


# --------------------------------------------------------------------------- price index


def _jevons_steps(d: pd.DataFrame) -> pd.DataFrame:
    """Week-to-week geometric-mean price relative over items priced in both weeks."""
    weeks = sorted(d["week_of"].unique())
    items = d.groupby(["week_of", "region", "sku"])["price_usd_hour"].min()
    rows = [{"week_of": weeks[0], "relative": 1.0, "matched": np.nan, "changed": np.nan}]
    for prev, cur in zip(weeks, weeks[1:]):
        a, b = items.loc[prev], items.loc[cur]
        both = a.index.intersection(b.index)
        if len(both) == 0:
            rows.append({"week_of": cur, "relative": np.nan, "matched": 0, "changed": 0})
            continue
        ratio = b.loc[both] / a.loc[both]
        rows.append({"week_of": cur, "relative": float(np.exp(np.log(ratio).mean())),
                     "matched": len(both),
                     "changed": int((np.abs(ratio - 1) > 1e-9).sum())})
    return pd.DataFrame(rows)


def price_index(history: pd.DataFrame, model: str | None = None) -> pd.DataFrame:
    """Chained matched-item (Jevons) price index per provider and price type, 100 at each
    provider's first week, next to the naive median per-GPU price on the same base.

    An item is one SKU in one region. Each week's step uses only items priced in both that
    week and the provider's previous collected week, so a new region or a new SKU entering
    the sample cannot move the index; the naive median moves whenever the mix does. Until
    2026-12 the history chart was the naive median, and AWS's H100 line "rose" 4% between
    2026-06 and 2026-12 because twelve dearer regions were added, while not one AWS on-demand
    price changed."""
    d = history[history["price_type"].isin(["ondemand", "spot"]) & (history["price_usd_hour"] > 0)]
    d = d[~labels.spot_at_par(d)]
    if model is not None:
        d = d[d["gpu_model"] == model]
    out = []
    for (provider, price_type), g in d.groupby(["provider", "price_type"]):
        steps = _jevons_steps(g)
        steps["index"] = 100 * steps["relative"].fillna(1.0).cumprod()
        naive = g.groupby("week_of")["price_usd_per_gpu_hour"].median()
        steps["naive_median"] = steps["week_of"].map(naive)
        base = steps["naive_median"].dropna()
        steps["naive_index"] = (100 * steps["naive_median"] / base.iloc[0]) if len(base) else np.nan
        steps["items"] = steps["week_of"].map(g.groupby("week_of").size())
        steps.insert(0, "price_type", price_type)
        steps.insert(0, "provider", provider)
        out.append(steps)
    cols = ["provider", "price_type", "week_of", "index", "relative", "matched", "changed",
            "items", "naive_median", "naive_index"]
    if not out:
        return pd.DataFrame(columns=cols)
    res = pd.concat(out, ignore_index=True)
    res.insert(1, "model", model or "all")
    return res[["provider", "model"] + cols[1:]]


# --------------------------------------------------------------------------- timeline


def timeline(history: pd.DataFrame) -> pd.DataFrame:
    """Launches and exits seen in the weekly snapshots: an accelerator model appearing at a
    provider, a frontier model reaching a new full region, a region starting or stopping GPU
    sales. What was there when counting started, in a provider's first collected week or in the
    first week the tracker could read a model (COUNTED_FROM) or date a region
    (REGIONS_DATED_FROM), is the starting inventory, not a launch, and is left out. An exit is a
    model or region absent from the provider's latest week after being there before."""
    d = history[history["price_type"].isin(["ondemand", "spot", "reserved"])]
    d = regions.annotate(d[["provider", "region", "gpu_model", "week_of"]].drop_duplicates())
    first_week = d.groupby("provider")["week_of"].transform("min")
    last_week = d.groupby("provider")["week_of"].transform("max")
    counted = pd.Series([COUNTED_FROM.get(k, "") for k in zip(d["provider"], d["gpu_model"])],
                        index=d.index, dtype=object)
    d = d.assign(start=first_week.where(first_week >= counted, counted), last_week=last_week)
    events = []

    def add(frame, keys, kind_in, kind_out, subject):
        # A region that opens with a newly readable model and a known one is still an opening, so
        # the start is the earliest among the rows of the group's own first week.
        opening = frame[frame["week_of"] == frame.groupby(keys)["week_of"].transform("min")]
        span = (frame.groupby(keys).agg(first=("week_of", "min"), last=("week_of", "max"),
                                        end=("last_week", "first"))
                     .join(opening.groupby(keys)["start"].min()).reset_index())
        for r in span.itertuples(index=False):
            rec = r._asdict()
            if rec["first"] > rec["start"]:
                events.append({"week_of": rec["first"], "provider": rec["provider"],
                               "kind": kind_in, "subject": subject(rec)})
            if rec["last"] < rec["end"]:
                events.append({"week_of": rec["last"], "provider": rec["provider"],
                               "kind": kind_out, "subject": subject(rec)})

    add(d, ["provider", "gpu_model"], "model launch", "model exit",
        lambda r: r["gpu_model"])
    prim = d[d["region_type"] == regions.PRIMARY]
    dated = prim["provider"].map(REGIONS_DATED_FROM).fillna("")
    prim = prim.assign(start=prim["start"].where(prim["start"] >= dated, dated))
    add(prim, ["provider", "region"], "region launch", "region exit", lambda r: r["region"])
    frontier = prim[prim["gpu_model"].isin(LAUNCH_MODELS)]
    add(frontier, ["provider", "gpu_model", "region"], "model reaches region",
        "model leaves region", lambda r: f"{r['gpu_model']} @ {r['region']}")
    out = pd.DataFrame(events, columns=["week_of", "provider", "kind", "subject"])
    return out.sort_values(["week_of", "provider", "kind", "subject"],
                           ascending=[False, True, True, True]).reset_index(drop=True)
