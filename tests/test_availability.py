"""A listed price counts only where, and how, the GPU can be bought.

A price list says what a machine would cost, not that it is there. Google's billing catalog
prices a GPU in every region under a pricing location; Azure's price list has GPU sizes in
regions where Microsoft's own availability table has none; and both Azure and AWS still price
machines they have withdrawn. Until 2026-12-24 the pages read every listed price as a region
that sells the GPU. The same week the tracker learned to read GPUs it had been missing, and would
have announced them as launches. (fetch_machines.py, common.audited, insights.timeline)"""
import json

import pandas as pd
import pytest

import common
import fetch_aws
import fetch_azure
import fetch_gcp
import fetch_machines
import insights
import labels
import regions
import run_all

WEEK = "2026-12-21"
L4 = "Nvidia L4 GPU running in Americas"
H100 = "Nvidia H100 80GB GPU running in Toronto"
RTX = "Standard_NC144lds_xl_RTXPRO6000BSE_v6"
RTX_SERIES = "Standard NClds xl RTXPRO6000BSE v6 - Series"


def _prices(*rows):
    """(day, provider, region, sku, model, price) -> a history as consolidate() returns it."""
    return pd.DataFrame([{
        "snapshot_date": day, "provider": provider, "region": region, "sku": sku,
        "gpu_model": model, "gpu_count": 1.0, "price_type": "ondemand", "price_usd_hour": price,
        "price_usd_per_gpu_hour": price, "source": "x"}
        for day, provider, region, sku, model, price in rows])


def _lists(**by_provider):
    """GCP={day: [(region, machine[, sizes]), ...]} -> the lists as load_machines() returns them."""
    return pd.DataFrame([{
        "snapshot_date": day, "week_of": common.week_of(day), "provider": provider,
        "region": row[0], "machine": row[1], "sizes": row[2] if len(row) > 2 else None,
        "list_date": day, "source": "x"}
        for provider, by_day in by_provider.items() for day, rows in by_day.items() for row in rows],
        columns=common.MACHINE_SCHEMA + ["week_of"])


# --------------------------------------------------------------------------- priced and there


def test_a_price_counts_only_where_the_region_has_the_machine():
    history = _prices((WEEK, "GCP", "us-central1", L4, "L4", 0.56),
                      (WEEK, "GCP", "us-west2", L4, "L4", 0.56),
                      (WEEK, "AWS", "us-east-1", "g6.xlarge", "L4", 0.80),
                      (WEEK, "AWS", "eu-west-1", "g6.xlarge", "L4", 0.89),
                      (WEEK, "Azure", "westus2", RTX, "RTX PRO 6000", 5.5),
                      (WEEK, "Azure", "eastus", RTX, "RTX PRO 6000", 5.5))
    machines = _lists(
        GCP={WEEK: [("us-central1", "g2-standard"), ("us-west2", "a2-highgpu")]},
        AWS={WEEK: [("us-east-1", "g6", "2xlarge xlarge"), ("eu-west-1", "g5", "xlarge")]},
        Azure={WEEK: [("westus2", RTX_SERIES), ("eastus", "NCas T4 v3-Series")]})
    got = common.audited(history, machines).set_index("region")
    assert got["machine"].to_dict() == {
        "us-central1": "g2-standard", "us-west2": None, "us-east-1": "g6.xlarge",
        "eu-west-1": None, "westus2": RTX, "eastus": None}
    assert len(got) == 6                              # nothing is deleted, only marked
    assert set(got.index[got["excluded"] == common.NO_MACHINE]) == {
        "us-west2", "eu-west-1", "eastus"}
    used = common.compared(common.audited(history, machines))
    assert sorted(used["region"]) == ["us-central1", "us-east-1", "westus2"]


def test_a_machine_no_list_covers_is_not_called_absent():
    """Nothing public says which regions have Azure's GB200 or Google's GB300 machines."""
    history = _prices(
        (WEEK, "Azure", "eastus", "Standard_ND128isr_NDR_GB200_v6", "GB200", 27.0),
        (WEEK, "Azure", "eastus", "Standard_NC6_Promo", "K80", 0.4),
        (WEEK, "GCP", "us-central1", "A4X Max Nvidia GB300 (1 gpu slice) running in Iowa", "GB300",
         21.5),
        (WEEK, "GCP", "us-central1", L4, "L4", 0.56))
    machines = _lists(Azure={WEEK: [("eastus", "NCas T4 v3-Series")]},
                      GCP={WEEK: [("us-central1", "a4-highgpu")]})
    got = common.audited(history, machines).set_index("gpu_model")["excluded"]
    assert got.to_dict() == {"GB200": common.ON_NO_LIST, "K80": common.NO_MACHINE,
                             "GB300": common.ON_NO_LIST, "L4": common.NO_MACHINE}


def test_aws_is_held_to_the_size_where_the_list_names_sizes():
    """The EC2 API answers size by size; AWS's page, used where the catalog has no answer, names
    only the family."""
    history = _prices((WEEK, "AWS", "us-east-1", "p5.4xlarge", "H100", 6.88),
                      (WEEK, "AWS", "us-west-2", "p5.4xlarge", "H100", 6.88),
                      (WEEK, "AWS", "ap-southeast-7", "g7e.2xlarge", "RTX PRO 6000", 4.0),
                      (WEEK, "AWS", "ap-southeast-7", "g6.xlarge", "L4", 1.0))
    machines = _lists(AWS={WEEK: [("us-east-1", "p5", "48xlarge 4xlarge"),
                                  ("us-west-2", "p5", "48xlarge"), ("ap-southeast-7", "g7e")]})
    got = common.audited(history, machines)
    assert dict(zip(zip(got["region"], got["sku"]), got["excluded"].isna())) == {
        ("us-east-1", "p5.4xlarge"): True, ("us-west-2", "p5.4xlarge"): False,
        ("ap-southeast-7", "g7e.2xlarge"): True, ("ap-southeast-7", "g6.xlarge"): False}


def test_places_no_page_compares_need_no_list():
    """AWS's Local Zones and Azure's government clouds are priced, and compared nowhere."""
    history = _prices((WEEK, "AWS", "us-west-2-lax-1", "g4dn.xlarge", "T4", 0.63),
                      (WEEK, "Azure", "usgovvirginia", "Standard_NC4as_T4_v3", "T4", 0.66))
    assert common.audited(history, _lists())["excluded"].isna().all()


def test_each_week_is_held_to_the_list_in_force_that_week():
    days = ["2026-06-10", "2026-06-15", "2026-06-22", "2026-06-29"]
    history = _prices(*[(d, "GCP", "us-west4", L4, "L4", 0.56) for d in days])
    machines = _lists(GCP={
        "2026-06-15": [("us-central1", "g2-standard")],
        "2026-06-22": [("us-central1", "g2-standard"), ("us-west4", "g2-standard")]})
    got = common.audited(history, machines).set_index("snapshot_date")["excluded"].isna()
    # Before the first list: the first one. A week without a list: the latest one before it.
    assert got.to_dict() == {days[0]: False, days[1]: False, days[2]: True, days[3]: True}


def test_the_machine_the_region_has_is_named():
    """Toronto has the A3 Edge and not the A3 High; the two share the H100 SKU, so the price
    counts, and the 8x H100 class can tell it is not its machine."""
    history = _prices((WEEK, "GCP", "northamerica-northeast2", H100, "H100", 9.8))
    machines = _lists(GCP={WEEK: [("northamerica-northeast2", "a3-edgegpu")]})
    assert common.audited(history, machines)["machine"].tolist() == ["a3-edgegpu"]


@pytest.mark.parametrize("provider, region, sku", [
    ("GCP", "us-central1", L4), ("AWS", "us-east-1", "g6.xlarge"),
    ("Azure", "eastus", "Standard_NC4as_T4_v3")])
def test_prices_without_any_machine_list_are_an_error(provider, region, sku):
    other = {"AWS": "GCP"}.get(provider, "AWS")
    with pytest.raises(FileNotFoundError, match=provider):
        common.audited(_prices((WEEK, provider, region, sku, "x", 1.0)),
                       _lists(**{other: {WEEK: [("us-central1", "g2-standard")]}}))


@pytest.mark.parametrize("sku, region, day, gone", [
    ("Standard_NV12s_v3", "eastus", "2026-09-30", False),
    ("Standard_NV12s_v3", "eastus", "2026-10-01", True),
    ("Standard_NV12s_v3", "uaenorth", WEEK, False),              # one more quarter there
    ("Standard_NV4as_v4", "eastus", "2026-10-12", True),
    ("Standard_NC6s_v3", "eastus", "2026-06-15", True),          # since 2025-09-30
    ("Standard_NC6s_v3", "usgovvirginia", WEEK, False),
    ("Standard_NC4as_T4_v3", "eastus", WEEK, False),
])
def test_an_azure_series_stops_counting_after_its_last_day(sku, region, day, gone):
    """Microsoft's table keeps a retired series as "Closing Down", so the list cannot tell."""
    machines = _lists(Azure={day: [(region, labels.azure_series(sku))]})
    got = common.audited(_prices((day, "Azure", region, sku, "x", 1.1)), machines).iloc[0]
    assert (got["excluded"], got["machine"]) == ((common.RETIRED, None) if gone else (None, sku))


@pytest.mark.parametrize("sku, families", [
    ("Nvidia H100 80GB GPU running in Americas", ("a3-highgpu", "a3-edgegpu")),
    ("Nvidia H100 80GB Mega GPU running in Americas", ("a3-megagpu",)),
    ("Nvidia H100 Mega 80GB GPU attached to DWS Defined Duration VMs running in Seoul",
     ("a3-megagpu",)),
    ("Nvidia H100 80GB Plus GPU running in Americas", ("a3-megagpu",)),
    ("H200 141GB GPU attached to Spot Preemptible VMs running in Belgium", ("a3-ultragpu",)),
    ("DWS Calendar Mode A4 Nvidia B200 (1 gpu slice) in Alabama", ("a4-highgpu",)),
    ("A4X Max Nvidia GB300 (1 gpu slice) no lssd running in Iowa", ("a4x-maxgpu",)),
    ("Nvidia Tesla A100 80GB GPU running in Virginia", ("a2-ultragpu",)),
    ("Nvidia Tesla A100 GPU running in Virginia", ("a2-highgpu", "a2-megagpu")),
    ("RTX 6000 96GB running in Iowa", ("g4-standard",)),
    ("Nvidia Tesla T4 GPU running in Iowa", ("n1 + T4",)),
    ("Nvidia Tesla P4 GPU running in Iowa", ("n1 + P4",)),
    ("Nvidia X9000 GPU running in Iowa", ()),          # unknown: left out, and warned about
])
def test_a_google_sku_names_the_machines_that_carry_it(sku, families):
    assert labels.gcp_machines(sku) == families


@pytest.mark.parametrize("size, series", [
    ("Standard_ND96isr_H100_v5", "NDsr H100 v5-Series"),
    ("Standard_ND96is_flex_H100_v5", "NDsr H100 v5-Series"),
    ("Standard_NC80adis_H100_v5", "NCadsH100_v5-series"),
    ("Standard_NCC40ads_H100_v5", "NCCadsH100_v5-series"),      # the confidential one
    ("Standard_ND96asr_v4", "NDasr A100 v4-Series"),
    ("Standard_ND96amsr_A100_v4", "NDamsr A100 v4-Series"),     # 80 GB per GPU, not 40
    ("Standard_NC36ds_xl_RTXPRO6000BSE_v6", "Standard NCds xl RTXPRO6000BSE v6 - Series"),
    (RTX, RTX_SERIES),
    ("Standard_NC6s_v3", "NCv3-Series"),
    ("Standard_NC4as_T4_v3", "NCas T4 v3-Series"),
    ("Standard_NV12s_v3", "NVv3-Series"),
    ("Standard_ND128isr_NDR_GB200_v6", None),                   # no row in Microsoft's table
])
def test_an_azure_size_is_looked_up_under_its_series(size, series):
    assert labels.azure_series(size) == series


def test_every_machine_priced_so_far_has_a_name_on_the_lists():
    """All 28 weeks collected up to 2026-12-24. A name that matches nothing would drop its
    prices from every comparison (later ones are warned about, run_all.unmatched_machines)."""
    history = pd.read_csv(common.CONSOLIDATED_CSV, usecols=["snapshot_date", "provider", "sku"])
    history = history[history["snapshot_date"] <= "2026-12-24"].drop_duplicates(["provider", "sku"])
    skus = history.groupby("provider")["sku"].agg(set)
    assert [s for s in skus["GCP"] if not labels.gcp_machines(s)] == []
    assert [s for s in skus["Azure"] if not labels.azure_series(s)
            and not labels.AZURE_WITHDRAWN.search(s) and not labels.on_no_list("Azure", s)] == []
    machines = common.load_machines()
    named = machines[machines["snapshot_date"] <= "2026-12-24"].groupby("provider")["machine"].agg(set)
    assert {labels.machine_names("AWS", s)[0] for s in skus["AWS"]} - named["AWS"] <= (
        labels.AWS_WITHDRAWN)
    assert {series for _, series in labels.AZURE_SERIES} <= named["Azure"]
    assert {m for _, families in labels.GCP_MACHINES for m in families} - named["GCP"] == (
        labels.GCP_UNLISTED | {"n1 + K80"})                     # K80: gone before the tracker began


@pytest.mark.parametrize("provider, sku, unlisted", [
    ("GCP", "A4X Max Nvidia GB300 (1 gpu slice) running in Iowa", True),
    ("GCP", "A4 Nvidia B200 (1 gpu slice) running in Iowa", False),
    ("GCP", "Nvidia X9000 GPU running in Iowa", False),         # unknown, which is something else
    ("Azure", "Standard_ND128isr_NDR_GB200_v6", True),
    ("Azure", "Standard_NC6_Promo", False),                     # withdrawn, not missing
    ("AWS", "p6-b300.48xlarge", False),
])
def test_machines_on_no_list_are_told_apart(provider, sku, unlisted):
    assert labels.on_no_list(provider, sku) == unlisted


def test_every_price_compared_is_for_a_machine_on_that_weeks_list():
    """The rule itself, on the real data, worked out separately from labels.offered_as."""
    used = regions.primary(regions.annotate(common.load_history()))
    machines = common.load_machines()
    for provider, d in used.groupby("provider"):
        lists = machines[machines["provider"] == provider]
        weeks = pd.DataFrame({"week_of": sorted(d["week_of"].unique())})
        have = sorted(lists["week_of"].unique())
        weeks["list_week"] = [max([w for w in have if w <= x] or have[:1]) for x in weeks["week_of"]]
        name = {"GCP": lambda r: r.machine, "AWS": lambda r: r.sku.split(".")[0],
                "Azure": lambda r: labels.azure_series(r.sku)}[provider]
        pairs = d[["week_of", "region", "sku", "machine"]].drop_duplicates().merge(weeks)
        pairs = pairs.assign(machine=[name(r) for r in pairs.itertuples()])
        found = pairs.merge(lists[["week_of", "region", "machine"]].rename(
            columns={"week_of": "list_week"}), on=["list_week", "region", "machine"], how="left",
            indicator=True)
        assert len(found) and (found["_merge"] == "both").all(), provider


# --------------------------------------------------------------------------- reading the lists


CATALOG = pd.DataFrame([
    ("a3-highgpu-8g", None, "us-central1", "us-central1-a"),
    ("a3-highgpu-1g", None, "us-central1", "us-central1-c"),
    ("g2-standard-4", None, "us-east4", "us-east4-a"),
    ("n2-standard-4", None, "us-east4", "us-east4-a"),        # no GPU
    (None, "T4", "europe-west1", "europe-west1-b"),
    (None, "H100", "us-central1", "us-central1-a"),           # the GPU's price row, not a machine
], columns=["InstanceType", "AcceleratorName", "Region", "AvailabilityZone"])


def test_googles_catalog_is_read_as_machines_by_region():
    got = fetch_machines.gcp_rows(CATALOG)
    assert sorted(zip(got["machine"], got["region"], got["zones"])) == [
        ("a3-highgpu", "us-central1", "us-central1-a us-central1-c"),
        ("g2-standard", "us-east4", "us-east4-a"),
        ("n1 + T4", "europe-west1", "europe-west1-b")]


def test_awss_catalog_is_read_as_families_and_sizes():
    got = fetch_machines.aws_rows(pd.DataFrame([
        ("p5.48xlarge", "us-east-1"), ("p5.4xlarge", "us-east-1"), ("p5.48xlarge", "us-east-1"),
        ("p6-b200.48xlarge", "us-west-2"), ("gr6f.4xlarge", "us-west-2"),
        ("inf2.xlarge", "us-west-2"), ("trn1n.32xlarge", "us-west-2"),
        ("m6i.xlarge", "us-east-1"), ("hpc7g.16xlarge", "us-east-1"),       # no accelerator
        ("vt1.3xlarge", "us-east-1"), ("f2.6xlarge", "us-east-1"),
    ], columns=["InstanceType", "Region"]))
    assert sorted(zip(got["machine"], got["region"], got["sizes"])) == [
        ("gr6f", "us-west-2", "4xlarge"), ("inf2", "us-west-2", "xlarge"),
        ("p5", "us-east-1", "48xlarge 4xlarge"), ("p6-b200", "us-west-2", "48xlarge"),
        ("trn1n", "us-west-2", "32xlarge")]


def _aws_page(*sections):
    """AWS's page of instance types by Region, as its Markdown source writes it."""
    return "# Amazon EC2 instance types by Region\n\nAn Amazon EC2 instance is tied to ...\n\n" + "".join(
        f"## Somewhere (City) — `{code}`\n<a name=\"instance-types-{code}\"></a>\n\n"
        "The following instance types are available in Somewhere (City).\n"
        "+ **General Purpose:** M6g \\| M7i-flex \\| T4g\n"
        f"+ **Accelerated Computing:** {accelerated}\n+ **Previous Generation:** M4 \\| P3dn\n\n"
        for code, accelerated in sections)


def test_awss_page_is_read_as_families():
    filler = [(f"xx-filler-{i}", "F2") for i in range(fetch_machines.MIN_AWS_PAGE_REGIONS)]
    got = fetch_machines.aws_page_rows(_aws_page(
        ("us-east-1", r"F2 \| G4dn \| Gr6f \| P3dn \| P6-B200 \| Trn1n \| VT1"),
        ("ap-southeast-7", "G7e"), *filler))
    got = got[~got["region"].str.startswith("xx-")]
    assert sorted(zip(got["region"], got["machine"])) == [
        ("ap-southeast-7", "g7e"), ("ap-southeast-7", "p3dn"), ("us-east-1", "g4dn"),
        ("us-east-1", "gr6f"), ("us-east-1", "p3dn"), ("us-east-1", "p6-b200"),
        ("us-east-1", "trn1n")]
    with pytest.raises(ValueError, match="looks changed"):
        fetch_machines.aws_page_rows(_aws_page(("us-east-1", "G4dn")))


def _azure_page(*rows):
    """Microsoft's page: a script that holds the whole table as one array."""
    table = [{"RegionName": region, "GeographyName": "x", "OfferingName": offering,
              "ProductSkuName": sku, "CurrentState": state} for region, offering, sku, state in rows]
    return ("<html><script>const regions = [];\nconst data = \n" + json.dumps(table, indent=2)
            + ";\nconst more = [1];</script></html>")


def test_microsofts_table_is_read_as_series_by_region():
    got = fetch_machines.azure_rows(_azure_page(
        ("Southeast Asia", "Virtual Machines", RTX_SERIES, "GA"),
        ("UAE Central *", "Virtual Machines", "NCas T4 v3-Series", "GA"),       # access restricted
        ("East US", "Virtual Machines", "NVv3-Series", "Closing Down"),
        ("East US", "Virtual Machines", "Dsv5-Series", "GA"),                   # no GPU
        ("East US", "Azure Machine Learning", "NCas T4 v3-Series", "GA"),       # not the VM
        ("Non Regional", "Virtual Machines", "NVv4-Series", "GA")))
    assert sorted(zip(got["region"], got["machine"], got["status"])) == [
        ("eastus", "NVv3-Series", "Closing Down"), ("southeastasia", RTX_SERIES, "GA"),
        ("uaecentral", "NCas T4 v3-Series", "GA")]
    with pytest.raises(ValueError, match="no longer carries"):
        fetch_machines.azure_rows("<html>a new design</html>")


@pytest.mark.parametrize("provider", ["gcp", "aws", "azure"])
def test_a_thin_machine_list_is_refused(monkeypatch, provider):
    aws = pd.DataFrame([("p5.48xlarge", "us-east-1")], columns=["InstanceType", "Region"])
    page = _azure_page(("East US", "Virtual Machines", "NDsr H100 v5-Series", "GA"))

    class Reply:
        text, headers = page, {}

    monkeypatch.setattr(fetch_machines, "_catalog", lambda cloud, *a, **k: (
        CATALOG if cloud == "gcp" else aws, "abc", "2026-12-22"))
    monkeypatch.setattr(fetch_machines, "_aws_page",
                        lambda: pd.DataFrame(columns=["region", "machine"]))
    monkeypatch.setattr(fetch_machines, "http_get", lambda *a, **k: Reply())
    with pytest.raises(ValueError, match="looks broken"):
        getattr(fetch_machines, f"fetch_{provider}")()


def test_aws_regions_the_catalog_lacks_come_from_awss_page(monkeypatch):
    families = {"g4dn": 15, "g5": 12, "p5": 8}
    catalog = pd.DataFrame([(f"{f}.48xlarge", f"r{i}") for f, n in families.items()
                            for i in range(n)], columns=["InstanceType", "Region"])
    page = pd.DataFrame([("r0", "g9"), ("ap-southeast-7", "g7e")], columns=["region", "machine"])
    monkeypatch.setattr(fetch_machines, "_catalog", lambda *a, **k: (catalog, "abc", "2026-12-22"))
    monkeypatch.setattr(fetch_machines, "_aws_page", lambda: page)
    got = fetch_machines.fetch_aws("2026-12-21").set_index(["region", "machine"])
    assert ("r0", "g9") not in got.index                        # the catalog answers for r0
    assert pd.isna(got.loc[("ap-southeast-7", "g7e"), "sizes"])
    assert got.loc[("r0", "p5"), "sizes"] == "48xlarge"
    assert list(got.reset_index().columns.sort_values()) == sorted(common.MACHINE_SCHEMA)


def test_a_past_week_gets_the_list_of_its_time(monkeypatch):
    """AWS's list was not rebuilt between 2026-03-31 and 2026-07-13."""
    commits = [("c3", "2026-07-20"), ("c2", "2026-07-14"), ("c1", "2026-07-13"),
               ("c0", "2026-03-31")]

    def api(url, params, **_):
        since, until = params.get("since", "2000"), params.get("until", "3000")
        found = [{"sha": sha, "commit": {"committer": {"date": f"{day}T12:00:00Z"}}}
                 for sha, day in commits if since < f"{day}T12:00:00Z" <= until]

        class Reply:
            @staticmethod
            def json():
                return found[:params["per_page"]]
        return Reply

    monkeypatch.setattr(fetch_machines, "http_get", api)
    version = fetch_machines.list_version
    assert version("aws") == ("c3", "2026-07-20")
    assert version("aws", "2026-07-14") == ("c2", "2026-07-14")
    assert version("aws", "2026-06-10") == ("c0", "2026-03-31")
    assert version("aws", "2026-06-10", max_age=14) == ("c1", "2026-07-13")   # the first after it
    assert version("aws", "2026-07-27", max_age=14) == ("c3", "2026-07-20")
    with pytest.raises(LookupError):
        version("aws", "2026-01-01")


# --------------------------------------------------------------------------- gates and warnings


H100_AT = {"GCP": (H100, "a3-highgpu"), "AWS": ("p5.48xlarge", "p5"),
           "Azure": ("Standard_ND96isr_H100_v5", "NDsr H100 v5-Series")}


def _h100(provider, n, day="2026-12-28"):
    """A history of H100 prices in n full regions, and a list with the machine in all of them."""
    geo = regions.load_geo()
    places = geo.loc[(geo["provider"] == provider) & (geo["region_type"] == regions.PRIMARY),
                     "region"].head(n)
    sku, machine = H100_AT[provider]
    return (_prices(*[(day, provider, r, sku, "H100", 9.8) for r in places]),
            _lists(**{provider: {day: [(r, machine) for r in places]}}))


@pytest.mark.parametrize("provider", ["GCP", "AWS", "Azure"])
def test_every_machine_list_has_its_own_gate(provider):
    history, machines = _h100(provider, 12)
    everything = common.audited(history, machines)
    assert run_all.validate_machines(everything, machines) == []
    stale = machines.assign(list_date="2026-10-01")
    assert any("last rebuilt" in p for p in run_all.validate_machines(everything, stale))
    missing = run_all.validate_machines(everything, machines.iloc[:0])
    assert missing == [f"{provider}: no list of machines by region"]
    history, machines = _h100(provider, 3)
    thin = run_all.validate_machines(common.audited(history, machines), machines)
    assert any("only 3 regions" in p for p in thin)


def test_a_machine_only_one_side_knows_is_reported():
    history = _prices((WEEK, "GCP", "us-central1", "Nvidia X9000 GPU running in Iowa", "X9", 1.0),
                      (WEEK, "AWS", "us-east-1", "g6.xlarge", "L4", 0.8),
                      (WEEK, "AWS", "us-east-1", "p9.48xlarge", "X9", 1.0),
                      (WEEK, "AWS", "us-east-1", "p3.2xlarge", "V100", 3.06),
                      (WEEK, "Azure", "eastus", "Standard_NX1_unheard_of", "unknown", 1.0),
                      (WEEK, "Azure", "eastus", "Standard_NC6_Promo", "K80", 0.4))
    known = _lists(AWS={WEEK: [("us-east-1", "g6", "xlarge"), ("us-east-1", "p9", "48xlarge")]},
                   Azure={WEEK: [("eastus", RTX_SERIES), ("eastus", "NP-series")]})
    google, azure = run_all.unmatched_machines(history, known)
    assert "X9000" in google and "Standard_NX1_unheard_of" in azure and "Promo" not in azure
    new = _lists(AWS={WEEK: [("us-east-1", "g6", "xlarge")]},
                 Azure={WEEK: [("eastus", "NDsr X9 v7-Series")]})
    said = run_all.unmatched_machines(history.iloc[1:4], new)
    assert len(said) == 2
    assert said[0].endswith(": p9") and "NDsr X9 v7-Series" in said[1]     # p3: known withdrawn


def test_a_google_machine_that_leaves_or_joins_the_list_is_reported():
    history = _prices((WEEK, "GCP", "us-central1", L4, "L4", 0.56),
                      (WEEK, "GCP", "us-central1", "Nvidia Tesla P100 GPU running in Iowa", "P100", 1.4),
                      (WEEK, "GCP", "us-central1", "A4X Max Nvidia GB300 (1 gpu slice) running in Iowa",
                       "GB300", 21.5))
    quiet = _lists(GCP={WEEK: [("us-central1", "g2-standard")]})   # P100: known withdrawn
    assert run_all.unmatched_machines(history, quiet) == []
    gone, = run_all.unmatched_machines(history, _lists(GCP={WEEK: [("us-central1", "a4-highgpu")]}))
    assert gone.endswith(": g2-standard")
    joined, = run_all.unmatched_machines(history, _lists(GCP={
        WEEK: [("us-central1", "g2-standard"), ("us-central1", "a4x-maxgpu")]}))
    assert "COUNTED_FROM" in joined and joined.endswith(": a4x-maxgpu")


# --------------------------------------------------------------------------- names the fetchers know


def _billing_sku(desc, usage="OnDemand"):
    return {"description": desc, "serviceRegions": ["us-central1"],
            "category": {"resourceGroup": "GPU", "usageType": usage},
            "pricingInfo": [{"pricingExpression": {"usageUnit": "h", "tieredRates": [
                {"unitPrice": {"units": "1", "nanos": 100000000}}]}}]}


def test_google_fetch_reads_the_g4_and_says_what_it_cannot_name(monkeypatch, capsys):
    class Reply:
        @staticmethod
        def json():
            return {"skus": [
                _billing_sku("RTX 6000 96GB running in Iowa"),
                _billing_sku("RTX 6000 96GB vGPU running in Iowa"),    # an eighth of one
                _billing_sku("Nvidia X9000 GPU running in Iowa"),
                _billing_sku("Commitment v1: RTX 6000 96GB in Iowa for 1 Year", "Commit1Yr")]}

    monkeypatch.setattr(fetch_gcp, "_auth", lambda: ({}, {}))
    monkeypatch.setattr(fetch_gcp, "http_get", lambda *a, **k: Reply())
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    got = fetch_gcp.fetch()
    assert list(zip(got["gpu_model"], got["price_usd_hour"])) == [("RTX PRO 6000", 1.1)]
    warned = capsys.readouterr().err
    assert "1 GPU SKU(s) skipped" in warned and "X9000" in warned


def test_aws_fetch_counts_awss_own_chips_and_says_what_it_cannot_count(monkeypatch, capsys):
    """Vantage gives AWS's own chips GPU = 0. Trainium3 went uncollected that way, without a word."""
    def instance(name, gpus=0, model=None, price="171.928"):
        return {"instance_type": name, "GPU": gpus, "GPU_model": model,
                "pricing": {"us-east-2": {"linux": {"ondemand": price}}}}

    class Reply:
        @staticmethod
        def json():
            return [instance("trn3.48xlarge"), instance("p5e.48xlarge", 8, "NVIDIA H200", "63.3"),
                    instance("trn9.48xlarge"), instance("dl1.24xlarge"), instance("m6i.xlarge")]

    monkeypatch.setattr(fetch_aws, "http_get", lambda *a, **k: Reply())
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    got = fetch_aws.fetch().set_index("sku")
    assert got["gpu_model"].to_dict() == {"p5e.48xlarge": "H200", "trn3.48xlarge": "Trainium3"}
    assert got.loc["trn3.48xlarge", "price_usd_per_gpu_hour"] == pytest.approx(10.7455)
    warned = capsys.readouterr().err
    assert "1 accelerated size(s) skipped" in warned and "trn9" in warned    # dl1: withdrawn


@pytest.mark.parametrize("sku, model", [
    (RTX, "RTX PRO 6000"),
    ("Standard_NV24ads_V710_v5", "V710"),
    ("Standard_NV36ads_A10_v5", "A10"),
    ("Standard_ND40s_v2", "V100"),                     # NDv2, not the P40 of the first ND series
    ("Standard_NX1_unheard_of", None),
])
def test_azure_sizes_are_named(sku, model):
    assert fetch_azure.classify_model(sku, "") == model


# --------------------------------------------------------------------------- not a launch


def _events(history):
    """The timeline of a history in which every price is for a machine that is there."""
    rows = {}
    for provider, d in history.groupby("provider"):
        for r in d.itertuples():
            rows.setdefault(provider, {}).setdefault(r.snapshot_date, []).append(
                (r.region, labels.machine_names(provider, r.sku)[0]))
    got = insights.timeline(common.compared(common.audited(history, _lists(**rows))))
    return set(zip(got["week_of"], got["kind"], got["subject"]))


def test_a_gpu_the_tracker_just_learned_to_read_is_not_a_launch():
    """Azure sold the RTX PRO 6000 before the tracker knew its name (insights.COUNTED_FROM).
    Its first week starts the count; a region that joins later is news."""
    nc = "Standard_NC40ads_H100_v5"
    assert _events(_prices(
        ("2026-12-14", "Azure", "eastus", nc, "H100", 6.98),
        ("2026-12-21", "Azure", "eastus", nc, "H100", 6.98),
        ("2026-12-21", "Azure", "eastus", RTX, "RTX PRO 6000", 5.5),
        ("2026-12-28", "Azure", "eastus", nc, "H100", 6.98),
        ("2026-12-28", "Azure", "eastus", RTX, "RTX PRO 6000", 5.5),
        ("2026-12-28", "Azure", "westus3", RTX, "RTX PRO 6000", 5.5))) == {
        ("2026-12-28", "model reaches region", "RTX PRO 6000 @ westus3"),
        ("2026-12-28", "region launch", "westus3")}


def test_a_machine_a_list_starts_to_carry_is_not_a_launch():
    """Google's GB300 machines are on no public list. The week one adds them is not the week they
    arrived (insights.UNDATED)."""
    gb300 = "A4X Max Nvidia GB300 (1 gpu slice) running in Iowa"
    history = _prices(*[(w, "GCP", "us-central1", sku, model, 1.0) for w in ("2026-12-21", "2026-12-28")
                        for sku, model in ((L4, "L4"), (gb300, "GB300"))])
    machines = _lists(GCP={"2026-12-21": [("us-central1", "g2-standard")],
                           "2026-12-28": [("us-central1", "g2-standard"), ("us-central1", "a4x-maxgpu")]})
    used = common.compared(common.audited(history, machines))
    assert set(zip(used["week_of"], used["gpu_model"])) == {
        ("2026-12-21", "L4"), ("2026-12-28", "L4"), ("2026-12-28", "GB300")}
    assert insights.timeline(used).empty


def test_azure_regions_are_dated_from_the_week_its_list_is_saved_weekly():
    """Before 2026-12-21 there are five archived copies of Microsoft's table, weeks apart, so the
    week a region first shows up on one is not the week it opened (insights.REGIONS_DATED_FROM)."""
    nd = "Standard_ND96isr_H100_v5"
    weeks = ["2026-11-02", "2026-11-09", "2026-12-21", "2026-12-28"]
    everywhere = [(w, "Azure", "eastus", nd, "H100", 12.3) for w in weeks]
    assert _events(_prices(
        *everywhere, *[(w, "Azure", "westus3", nd, "H100", 12.3) for w in weeks[1:]],
        (weeks[3], "Azure", "swedencentral", nd, "H100", 12.3))) == {
        ("2026-12-28", "model reaches region", "H100 @ swedencentral"),
        ("2026-12-28", "region launch", "swedencentral")}


def test_what_is_collected_in_mid_week_counts_without_replacing_the_rest():
    """2026-12-24: the G4's prices were first collected on a Thursday, after Monday's snapshot."""
    history = _prices(("2026-12-21", "GCP", "us-central1", L4, "L4", 0.56),
                      ("2026-12-24", "GCP", "us-central1", L4, "L4", 0.99),
                      ("2026-12-24", "GCP", "us-central1", "RTX 6000 96GB running in Iowa",
                       "RTX PRO 6000", 1.1))
    wk = common.weekly(history).set_index("gpu_model")["price_usd_hour"]
    assert wk.to_dict() == {"L4": 0.56, "RTX PRO 6000": 1.1}
