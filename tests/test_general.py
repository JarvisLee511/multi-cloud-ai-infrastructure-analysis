"""General cloud prices: the like-for-like VM, tiered storage and egress, and the region table."""
import pandas as pd
import pytest

import general


def _rows(*rows):
    cols = ["week_of", "provider", "region", "product", "sku", "price_type", "unit",
            "tier_start", "price_usd"]
    return pd.DataFrame([dict(zip(cols, r)) for r in rows])


W = pd.Timestamp("2026-12-21")


def test_google_vm_is_assembled_from_n2_vcpu_and_ram_rates():
    df = _rows(
        (W, "GCP", "us-central1", "host_cpu", "N2", "ondemand", "vcpu_hour", 0, 0.031611),
        (W, "GCP", "us-central1", "host_ram", "N2", "ondemand", "gib_hour", 0, 0.004237),
        (W, "GCP", "us-central1", "host_cpu", "N1 Predefined", "ondemand", "vcpu_hour", 0, 0.03),
        (W, "AWS", "us-east-1", "vm", "m6i.xlarge", "ondemand", "hour", 0, 0.192),
    )
    got = general.vm_prices(df).set_index("provider")
    assert got.loc["GCP", "usd_per_hour"] == pytest.approx(0.194236)  # published n2-standard-4
    assert got.loc["GCP", "machine"] == "n2-standard-4"
    assert got.loc["AWS", "usd_per_hour"] == 0.192
    assert got.loc["AWS", "machine"] == "m6i.xlarge"


def test_google_vm_needs_both_rates():
    df = _rows((W, "GCP", "us-central1", "host_cpu", "N2", "ondemand", "vcpu_hour", 0, 0.031611))
    assert general.vm_prices(df).empty


def test_tiered_cost_walks_the_tiers():
    azure = [[0.0, 0.0], [100.0, 0.087], [10335.0, 0.083]]
    assert general.tiered_cost(azure, 50) == 0
    assert general.tiered_cost(azure, 5_000) == pytest.approx(4_900 * 0.087)
    assert general.tiered_cost(azure, 20_000) == pytest.approx(10_235 * 0.087 + 9_665 * 0.083)
    assert general.egress_at(azure, 0) == 0


def test_aws_free_allowance_comes_off_the_first_tier():
    aws = [[0.0, 0.09], [10240.0, 0.085]]
    tiers = general.with_allowance("AWS", aws)
    assert tiers == [[0.0, 0.0], [100.0, 0.09], [10240.0, 0.085]]
    assert general.tiered_cost(tiers, 5_000) == pytest.approx(4_900 * 0.09)
    assert general.tiered_cost(tiers, 80) == 0
    assert general.with_allowance("Azure", [[0.0, 0.0], [100.0, 0.087]]) == [[0.0, 0.0],
                                                                              [100.0, 0.087]]


def test_storage_takes_the_first_tier():
    df = _rows(
        (W, "AWS", "us-east-1", "storage", "S3 Standard", "ondemand", "gb_month", 51200, 0.022),
        (W, "AWS", "us-east-1", "storage", "S3 Standard", "ondemand", "gb_month", 0, 0.023),
    )
    assert general.storage_prices(df)["usd_per_gb_month"].tolist() == [0.023]


def test_region_table_keeps_full_regions_and_latest_week():
    old = W - pd.Timedelta(days=7)
    df = _rows(
        (old, "AWS", "us-east-1", "vm", "m6i.xlarge", "ondemand", "hour", 0, 0.5),
        (W, "AWS", "us-east-1", "vm", "m6i.xlarge", "ondemand", "hour", 0, 0.192),
        (W, "AWS", "us-east-1", "vm", "m6i.xlarge", "spot", "hour", 0, 0.08),
        (W, "AWS", "us-east-1", "storage", "S3 Standard", "ondemand", "gb_month", 0, 0.023),
        (W, "AWS", "us-east-1", "egress", "Internet egress", "ondemand", "gb", 0, 0.09),
        (W, "AWS", "us-east-1-bos-1", "vm", "m6i.xlarge", "ondemand", "hour", 0, 0.24),
    )
    got = general.region_table(df, egress_gb=5_000)
    assert got["region"].tolist() == ["us-east-1"]
    row = got.iloc[0]
    assert row["vm_ondemand"] == 0.192 and row["vm_spot"] == 0.08
    assert row["usd_per_gb_month"] == 0.023
    assert row["egress_per_gb"] == pytest.approx(4_900 * 0.09 / 5_000)
    assert row["market"] == "US East"
