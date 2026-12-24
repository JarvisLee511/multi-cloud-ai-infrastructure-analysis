"""Region types, spot pairing, like-for-like classes and the general-price parsers.

Each test pins down a way the comparison pages were wrong before 2026-12: edge zones counted
as regions, Google missing from every spot comparison, and Google GPU prices compared without
the host VM and Local SSD that AWS and Azure include."""
import pandas as pd
import pytest

import classes
import common
import fetch_general
import labels
import regions

# --------------------------------------------------------------------------- regions


def test_aws_zone_codes_are_classified():
    assert regions.aws_zone_type("us-east-1") == "region"
    assert regions.aws_zone_type("us-east-1-bos-1") == "local zone"
    assert regions.aws_zone_type("ap-southeast-1-sggov-sin-1") == "local zone"
    assert regions.aws_zone_type("us-east-1-wl1-atl1") == "wavelength zone"
    assert regions.aws_zone_type("us-west-2-wl1") == "wavelength zone"
    assert regions.aws_zone_type("us-gov-west-1") == "government"


def test_primary_keeps_full_regions_only():
    df = pd.DataFrame({"provider": ["AWS", "AWS", "Azure", "Azure", "GCP"],
                       "region": ["us-east-1", "us-east-1-bos-1", "attatlanta1",
                                  "usgovvirginia", "us-central1"]})
    got = regions.primary(regions.annotate(df))
    assert list(got["region"]) == ["us-east-1", "us-central1"]
    assert list(got["market"]) == ["US East", "US Central"]


def test_region_codes_that_are_priced_but_not_open_are_not_full_regions():
    df = pd.DataFrame({"provider": ["Azure", "Azure", "GCP", "GCP"],
                       "region": ["eastus3", "saudiarabiaeast", "us-east7", "us-east4"]})
    got = regions.annotate(df).set_index("region")["region_type"]
    assert got.to_dict() == {"eastus3": "unlisted", "saudiarabiaeast": "preview",
                             "us-east7": "unlisted", "us-east4": "region"}
    assert list(regions.primary(regions.annotate(df))["region"]) == ["us-east4"]
    assert regions.unmapped(df) == []          # known codes, so nothing to warn about
    geo = regions.load_geo()                   # every such code says why, and when it was checked
    held_back = geo[geo["region_type"].isin(["unlisted", "preview"])]
    assert held_back["note"].str.contains(r"20\d\d-\d\d-\d\d").all()


def test_every_full_region_in_the_table_has_a_market():
    geo = regions.load_geo()
    assert set(geo["region_type"]) <= set(regions.REGION_TYPES)
    full = geo[geo["region_type"] == "region"]
    assert (full["market"] != "").all() and (full["country"] != "").all()
    assert not geo.duplicated(["provider", "region"]).any()


def test_unmapped_lists_new_full_regions_but_not_new_zones():
    df = pd.DataFrame({"provider": ["AWS", "AWS", "Azure"],
                       "region": ["xx-new-1", "us-east-1-zzz-1", "brandnewregion"]})
    assert regions.unmapped(df) == ["AWS xx-new-1", "Azure brandnewregion"]


# --------------------------------------------------------------------------- spot pairing


def test_google_spot_sku_finds_its_ondemand_twin():
    assert labels.ondemand_sku(
        "GCP", "Nvidia L4 GPU attached to Spot Preemptible VMs running in Americas"
    ) == "Nvidia L4 GPU running in Americas"
    assert labels.ondemand_sku(
        "GCP", "Spot Preemptible A4 Nvidia B200 (1 gpu slice) running in Netherlands"
    ) == "A4 Nvidia B200 (1 gpu slice) running in Netherlands"
    assert labels.ondemand_sku("AWS", "p5.48xlarge") == "p5.48xlarge"


def test_gb300_is_not_read_as_b300():
    assert labels.aws_model("p6e-gb300.36xlarge", "NVIDIA GB300") == "GB300"
    assert labels.aws_model("p6-b300.48xlarge", "NVIDIA B300") == "B300"


# --------------------------------------------------------------------------- classes


def _gpu(week, provider, region, sku, price_type, price):
    return {"week_of": week, "snapshot_date": week, "provider": provider, "region": region,
            "sku": sku, "gpu_model": "H100", "gpu_count": 8.0 if provider != "GCP" else 1.0,
            "price_type": price_type, "price_usd_hour": price}


def _host(week, region, family, price_type, cpu, ram, ssd=None):
    base = {"week_of": week, "snapshot_date": week, "provider": "GCP", "region": region,
            "sku": family, "price_type": price_type, "tier_start": 0, "source": "x"}
    rows = [{**base, "product": "host_cpu", "unit": "vcpu_hour", "price_usd": cpu},
            {**base, "product": "host_ram", "unit": "gib_hour", "price_usd": ram}]
    if ssd is not None:
        rows.append({**base, "product": "host_ssd", "sku": "Local SSD", "unit": "gib_month",
                     "price_usd": ssd})
    return rows


A3_RATES = ("us-east4", "A3", "ondemand", 0.025498, 0.00222, 0.08)


def test_google_class_price_adds_the_host_vm_and_its_local_ssd():
    history = pd.DataFrame([
        _gpu("2026-12-21", "GCP", "us-east4", "Nvidia H100 80GB GPU running in Virginia",
             "ondemand", 9.796551),
        _gpu("2026-12-21", "GCP", "us-east4", "Nvidia H100 80GB Mega GPU running in Virginia",
             "ondemand", 10.34428),      # A3 Mega: a different machine, not this class
        _gpu("2026-12-21", "AWS", "us-east-1", "p5.48xlarge", "ondemand", 55.04),
    ])
    general = pd.DataFrame(_host("2026-12-21", *A3_RATES))
    got = classes.class_prices(history, general)
    h = got[got["class_id"] == "8x-h100"].set_index("provider")
    # 9.796551 + (208 x 0.025498 + 1872 x 0.00222 + 6000 x 0.08 / 730) / 8 = 11.06
    assert round(h.loc["GCP", "price_per_gpu"], 2) == 11.06
    assert round(h.loc["GCP", "host_part"], 2) == 1.26
    assert h.loc["AWS", "price_per_gpu"] == 55.04 / 8
    assert not h.loc["GCP", "host_backfilled"]


def test_weeks_before_host_collection_are_backfilled_and_flagged():
    history = pd.DataFrame([
        _gpu("2026-11-30", "GCP", "us-east4", "Nvidia H100 80GB GPU running in Virginia",
             "ondemand", 9.796551),
        _gpu("2026-12-21", "GCP", "us-east4", "Nvidia H100 80GB GPU running in Virginia",
             "ondemand", 9.796551),
    ])
    general = pd.DataFrame(_host("2026-12-21", *A3_RATES))
    got = classes.class_prices(history, general)
    got = got[got["class_id"] == "8x-h100"].set_index("week_of")
    assert got.loc["2026-11-30", "host_backfilled"]
    assert not got.loc["2026-12-21", "host_backfilled"]
    assert got.loc["2026-11-30", "price_per_gpu"] == got.loc["2026-12-21", "price_per_gpu"]


def test_google_spot_class_uses_spot_host_rates():
    history = pd.DataFrame([_gpu(
        "2026-12-21", "GCP", "us-central1",
        "Nvidia L4 GPU attached to Spot Preemptible VMs running in Americas", "spot", 0.2)])
    general = pd.DataFrame(_host("2026-12-21", "us-central1", "G2", "spot", 0.01, 0.001)
                           + _host("2026-12-21", "us-central1", "G2", "ondemand", 0.025, 0.003))
    got = classes.class_prices(history, general)
    l4 = got[got["class_id"] == "1x-l4"].iloc[0]
    assert l4["price_type"] == "spot"
    assert round(l4["price_per_gpu"], 4) == round(0.2 + 4 * 0.01 + 16 * 0.001, 4)


def test_slice_priced_machines_need_no_host_rates():
    history = pd.DataFrame([_gpu("2026-12-21", "GCP", "us-central1",
                                 "A4 Nvidia B200 (1 gpu slice) running in Americas",
                                 "reserved", 16.11)])
    got = classes.class_prices(history, pd.DataFrame(columns=common.GENERAL_SCHEMA + ["week_of"]))
    b200 = got[got["class_id"] == "8x-b200"].iloc[0]
    assert b200["price_per_gpu"] == 16.11 and b200["host_part"] == 0
    assert b200["price_type"] == "reserved"


def test_machines_google_does_not_sell_on_demand_get_no_on_demand_price():
    """The H100 SKU is shared by the eight-GPU A3 High, sold on demand, and the one-GPU size,
    which is not. The H200 machine starts at Spot or on a reservation, billed at the on-demand
    rates of its host."""
    h100 = "Nvidia H100 80GB GPU running in Virginia"
    history = pd.DataFrame([
        _gpu("2026-12-21", "GCP", "us-east4", h100, "ondemand", 9.796551),
        _gpu("2026-12-21", "GCP", "us-east4", h100.replace(
            "running", "attached to Spot Preemptible VMs running"), "spot", 1.0),
        _gpu("2026-12-21", "GCP", "us-east4", "H200 141GB GPU running in Virginia",
             "reserved", 9.0),
    ])
    general = pd.DataFrame(
        _host("2026-12-21", *A3_RATES)
        + _host("2026-12-21", "us-east4", "A3", "spot", 0.004, 0.0005, 0.02)
        + _host("2026-12-21", "us-east4", "A3Ultra", "ondemand", 0.02, 0.002))
    got = classes.class_prices(history, general)
    sold = got.groupby("class_id")["price_type"].agg(set).to_dict()
    assert sold == {"8x-h100": {"ondemand", "spot"}, "1x-h100": {"spot"},
                    "8x-h200": {"reserved"}}
    h200 = got.loc[got["class_id"] == "8x-h200", "host_part"].iloc[0]
    assert h200 == pytest.approx((224 * 0.02 + 2952 * 0.002 + 12000 * 0.08 / 730) / 8)


def test_every_class_names_machines_the_tracker_can_price():
    table = classes.machines_table()
    assert table.groupby("class_id")["provider"].nunique().min() >= 2
    gcp = [m for c in classes.CLASSES for p, m in c.machines.items() if p == "GCP"]
    assert all(m.gpu_sku for m in gcp)
    assert all((m.host is None) or (m.vcpus and m.ram_gib) for m in gcp)
    families = {f for _, fs in labels.GCP_MACHINES for f in fs}
    assert {m.family for m in gcp} <= families      # or the region check would drop the class


# --------------------------------------------------------------------------- general prices


def test_aws_general_rows_map_display_names_to_codes():
    locations = {"US East (N. Virginia)": {"code": "us-east-1", "type": "AWS Region"},
                 "US East (Boston)": {"code": "us-east-1-bos-1", "type": "AWS Local Zone"}}
    s3 = {"regions": {"US East (N. Virginia)": {
        "Standard Storage First 50 TB per GB Mo": {"price": "0.023"}},
        "EU": {"Standard Storage First 50 TB per GB Mo": {"price": "0.025"}}}}
    transfer = {"regions": {"US East (N. Virginia)": {
        "DataTransfer External Outbound Next 10 TB": {"price": "0.09", "StartingRange": "0"},
        "DataTransfer External Outbound Next 40 TB": {"price": "0.085",
                                                      "StartingRange": "10240"}}}}
    instances = [{"instance_type": "m6i.xlarge", "pricing": {"us-east-1": {"linux": {
        "ondemand": "0.192", "spot_avg": "0.08"}}}}]
    rows = fetch_general.aws_rows(instances, locations, s3, transfer)
    got = {(r["product"], r["price_type"], r["tier_start"]): float(r["price_usd"]) for r in rows}
    assert got == {("vm", "ondemand", 0): 0.192, ("vm", "spot", 0): 0.08,
                   ("storage", "ondemand", 0): 0.023, ("egress", "ondemand", 0.0): 0.09,
                   ("egress", "ondemand", 10240.0): 0.085}


def test_azure_general_rows_skip_windows_and_low_priority():
    items = [{"armRegionName": "eastus", "productName": "Virtual Machines Dsv5 Series",
              "skuName": "Standard_D4s_v5", "retailPrice": 0.192},
             {"armRegionName": "eastus", "productName": "Virtual Machines Dsv5 Series",
              "skuName": "Standard_D4s_v5 Spot", "retailPrice": 0.04},
             {"armRegionName": "eastus", "productName": "Virtual Machines Dsv5 Series Windows",
              "skuName": "Standard_D4s_v5", "retailPrice": 0.376},
             {"armRegionName": "eastus", "productName": "Virtual Machines Dsv5 Series",
              "skuName": "Standard_D4s_v5 Low Priority", "retailPrice": 0.03},
             {"armRegionName": "Global", "productName": "Virtual Machines Dsv5 Series",
              "skuName": "Standard_D4s_v5", "retailPrice": 0.2}]
    rows = fetch_general.azure_rows("vm", items)
    assert sorted((r["price_type"], r["price_usd"]) for r in rows) == [
        ("ondemand", 0.192), ("spot", 0.04)]


def _sku(desc, regions_, tiers, usage="OnDemand", group="CPU"):
    return {"description": desc, "serviceRegions": regions_,
            "category": {"resourceGroup": group, "usageType": usage},
            "pricingInfo": [{"pricingExpression": {"tieredRates": [
                {"startUsageAmount": s, "unitPrice": {"units": str(int(p)),
                                                      "nanos": round((p % 1) * 1e9)}}
                for s, p in tiers]}}]}


def test_gcp_general_rows_read_host_rates_and_local_egress():
    skus = [
        _sku("A3 Instance Core running in Americas", ["us-central1"], [(0, 0.025498)]),
        _sku("Spot Preemptible A3 Instance Ram running in Americas", ["us-central1"],
             [(0, 0.0009)], usage="Preemptible", group="RAM"),
        _sku("DWS Defined Duration A3 Core running in Americas", ["us-central1"], [(0, 0.02)]),
        _sku("SSD backed Local Storage", ["us-central1"], [(0, 0.08)], group="LocalSSD"),
        _sku("SSD backed Local Storage attached to Spot Preemptible VMs", ["us-central1"],
             [(0, 0.0478)], usage="Preemptible", group="LocalSSD"),
        _sku("SSD backed Local Storage attached to DWS Defined Duration VMs", ["us-central1"],
             [(0, 0.05)], group="LocalSSD"),
        _sku("Network Internet Data Transfer Out from Americas to Americas", ["us-central1"],
             [(0, 0.0), (1, 0.12), (1024, 0.11)], group="PremiumInternetEgress"),
        _sku("Network Internet Data Transfer Out from Americas to EMEA", ["us-central1"],
             [(0, 0.12)], group="PremiumInternetEgress"),
    ]
    rows = fetch_general.gcp_compute_rows(skus, {"us-central1": "North America"})
    host = [(r["product"], r["sku"], r["price_type"]) for r in rows if r["product"] != "egress"]
    assert host == [("host_cpu", "A3", "ondemand"), ("host_ram", "A3", "spot"),
                    ("host_ssd", "Local SSD", "ondemand"), ("host_ssd", "Local SSD", "spot")]
    egress = [(r["sku"], r["tier_start"], round(r["price_usd"], 2)) for r in rows
              if r["product"] == "egress"]
    assert egress == [("Premium tier to Americas", 0.0, 0.0),
                      ("Premium tier to Americas", 1.0, 0.12),
                      ("Premium tier to Americas", 1024.0, 0.11)]


def test_free_egress_tier_survives_finalize_but_a_free_vm_does_not():
    df = common.finalize_general([
        {"region": "eastus", "product": "egress", "sku": "Internet egress",
         "price_type": "ondemand", "unit": "gb", "tier_start": 0, "price_usd": 0.0},
        {"region": "eastus", "product": "vm", "sku": "Standard_D4s_v5",
         "price_type": "ondemand", "unit": "hour", "tier_start": 0, "price_usd": 0.0},
    ], provider="Azure", source="x")
    assert list(df["product"]) == ["egress"]


# --------------------------------------------------------------------------- derived views

import insights  # noqa: E402


def _row(week, provider, region, sku, price_type, price, model="H100", count=1.0):
    return {"week_of": week, "snapshot_date": week, "provider": provider, "region": region,
            "sku": sku, "gpu_model": model, "gpu_count": count, "price_type": price_type,
            "price_usd_hour": price, "price_usd_per_gpu_hour": price / count}


def test_azure_spot_listed_at_par_is_not_a_spot_price():
    df = pd.DataFrame([
        _row("2026-12-21", "Azure", "eastus2", "Standard_ND96isr_H200_v5", "ondemand", 84.8, "H200", 8),
        _row("2026-12-21", "Azure", "eastus2", "Standard_ND96isr_H200_v5", "spot", 84.8, "H200", 8),
        _row("2026-12-21", "Azure", "eastus2", "Standard_NC40ads_H100_v5", "ondemand", 6.98),
        _row("2026-12-21", "Azure", "eastus2", "Standard_NC40ads_H100_v5", "spot", 1.4),
        _row("2026-12-21", "AWS", "us-east-1", "p5.4xlarge", "ondemand", 6.88),
        _row("2026-12-21", "AWS", "us-east-1", "p5.4xlarge", "spot", 6.88),  # at the cap: real
    ])
    assert list(df.loc[labels.spot_at_par(df), "sku"]) == ["Standard_ND96isr_H200_v5"]
    pairs = insights.spot_pairs(df)
    assert sorted(pairs["sku"]) == ["Standard_NC40ads_H100_v5", "p5.4xlarge"]


def test_google_spot_is_paired_with_its_ondemand_twin():
    df = pd.DataFrame([
        _row("2026-12-21", "GCP", "us-central1", "Nvidia L4 GPU running in Americas",
             "ondemand", 0.56, "L4"),
        _row("2026-12-21", "GCP", "us-central1",
             "Nvidia L4 GPU attached to Spot Preemptible VMs running in Americas", "spot", 0.0616, "L4"),
    ])
    pairs = insights.spot_pairs(df)
    assert len(pairs) == 1 and round(pairs["discount"].iloc[0], 2) == 0.89


def test_chained_index_ignores_new_regions_the_naive_median_does_not():
    # Week 2 adds a dearer region; no existing price changes.
    w1 = [_row("2026-06-08", "AWS", "us-east-1", "p5.4xlarge", "ondemand", 6.88)]
    w2 = w1 + [_row("2026-06-15", "AWS", "us-east-1", "p5.4xlarge", "ondemand", 6.88),
               _row("2026-06-15", "AWS", "sa-east-1", "p5.4xlarge", "ondemand", 11.56)]
    w2 = [dict(r, week_of=r["week_of"]) for r in w2]
    idx = insights.price_index(pd.DataFrame(w2), "H100").set_index("week_of")
    assert idx.loc["2026-06-15", "index"] == 100.0
    assert idx.loc["2026-06-15", "naive_index"] > 100.0
    assert idx.loc["2026-06-15", "matched"] == 1


def test_chained_index_follows_matched_price_changes():
    rows = [_row("2026-06-08", "GCP", "r1", "a", "spot", 2.0),
            _row("2026-06-08", "GCP", "r2", "b", "spot", 4.0),
            _row("2026-06-15", "GCP", "r1", "a", "spot", 1.0),   # halves
            _row("2026-06-15", "GCP", "r2", "b", "spot", 8.0)]   # doubles
    idx = insights.price_index(pd.DataFrame(rows)).set_index("week_of")
    assert round(idx.loc["2026-06-15", "index"], 6) == 100.0     # geometric mean of 0.5 and 2
    assert idx.loc["2026-06-15", "changed"] == 2


def test_market_table_picks_each_providers_cheapest_region_in_the_market():
    cp = pd.DataFrame([
        {"class_id": "8x-h100", "provider": "AWS", "region": "us-east-1", "price_type": "ondemand",
         "price_per_gpu": 6.88, "market": "US East", "continent": "North America", "city": "x"},
        {"class_id": "8x-h100", "provider": "AWS", "region": "us-east-2", "price_type": "ondemand",
         "price_per_gpu": 7.50, "market": "US East", "continent": "North America", "city": "y"},
        {"class_id": "8x-h100", "provider": "GCP", "region": "us-east4", "price_type": "ondemand",
         "price_per_gpu": 10.98, "market": "US East", "continent": "North America", "city": "z"},
    ])
    table = insights.market_table(cp)
    assert dict(zip(table["provider"], table["region"])) == {"AWS": "us-east-1", "GCP": "us-east4"}
    assert dict(zip(table["provider"], table["regions"])) == {"AWS": 2, "GCP": 1}
    summary = insights.market_summary(table).iloc[0]
    assert summary["cheapest"] == "AWS" and round(summary["spread_pct"], 1) == 59.6


def test_timeline_skips_the_starting_inventory():
    rows = [_row("2026-06-08", "AWS", "us-east-1", "p5.4xlarge", "ondemand", 6.88),
            _row("2026-06-15", "AWS", "us-east-1", "p5.4xlarge", "ondemand", 6.88),
            _row("2026-06-15", "AWS", "us-east-1", "p6-b300.48xlarge", "ondemand", 142.4, "B300", 8),
            _row("2026-06-08", "AWS", "eu-west-1", "p5.4xlarge", "ondemand", 7.2)]
    tl = insights.timeline(pd.DataFrame(rows))
    got = set(zip(tl["kind"], tl["subject"]))
    assert ("model launch", "B300") in got
    assert ("model launch", "H100") not in got
    assert ("region exit", "eu-west-1") in got
