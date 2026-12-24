"""The JSON the dashboards render from (docs/data/*.json): its shape and the invariants the
pages rely on. The browser recomputes nothing these files do not carry."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import export_data as ex
from common import GENERAL_SCHEMA, load_general
from regions import load_geo

ROOT = Path(__file__).resolve().parents[1]


def test_table_is_column_oriented_with_nulls_and_per_column_rounding():
    df = pd.DataFrame({"a": ["x", None], "b": [1.234567891, np.nan],
                       "c": [np.int64(3), np.int64(4)], "d": [np.bool_(True), np.bool_(False)]})
    t = ex.table(df, ["a", "b", "c", "d"], {"b": 2})
    assert t["cols"] == ["a", "b", "c", "d"]
    assert t["rows"] == [["x", 1.23, 3, True], [None, None, 4, False]]
    json.dumps(t, allow_nan=False)  # NaN never reaches the browser


def test_cloud_payload_before_the_first_general_collection_is_empty():
    out = ex.cloud_payload(pd.DataFrame(columns=GENERAL_SCHEMA + ["week_of"]))
    assert out["rows"]["rows"] == []


@pytest.fixture(scope="module")
def payload():
    path = ROOT / "data" / "gpu_price_history.csv"
    if not path.exists():
        pytest.skip("consolidated history not built")
    return ex.gpu_payload(pd.read_csv(path), load_general())


def test_every_table_is_rectangular_and_nan_free(payload):
    json.dumps(payload, allow_nan=False)
    tables = {k: v for k, v in payload.items() if isinstance(v, dict) and "cols" in v}
    assert {"regions", "class_prices", "model_region", "spot", "index", "class_history",
            "timeline"} <= set(tables)
    for key, t in tables.items():
        assert all(len(r) == len(t["cols"]) for r in t["rows"]), key


def test_every_chained_index_starts_at_100(payload):
    idx = pd.DataFrame(payload["index"]["rows"], columns=payload["index"]["cols"])
    idx = idx.dropna(subset=["index"]).sort_values("week_of")
    first = idx.groupby(["model", "provider", "price_type"], dropna=False).head(1)
    assert len(first) and np.allclose(first["index"], 100)


def test_class_prices_name_only_known_classes_and_providers(payload):
    cp = pd.DataFrame(payload["class_prices"]["rows"], columns=payload["class_prices"]["cols"])
    known = {c["id"]: set(c["machines"]) for c in payload["classes"]}
    assert len(cp) and set(cp["class_id"]) <= set(known)
    for cid, prov in zip(cp["class_id"], cp["provider"]):
        assert prov in known[cid], (cid, prov)
    assert (cp["price_per_gpu"] > 0).all()
    assert np.allclose(cp["gpu_part"] + cp["host_part"], cp["price_per_gpu"], atol=1e-3)


def test_google_machines_it_does_not_sell_on_demand_are_not_shown_on_demand(payload):
    cp = pd.DataFrame(payload["class_prices"]["rows"], columns=payload["class_prices"]["cols"])
    od = cp[(cp["provider"] == "GCP") & (cp["price_type"] == "ondemand")]
    no_sale = {"1x-h100", "8x-h200", "8x-b200"}
    assert len(od) and not set(od["class_id"]) & no_sale
    # ... and the page is told so, because it explains the gap to the reader.
    sold = {c["id"]: c["machines"]["GCP"]["sold"] for c in payload["classes"]}
    assert {c for c, how in sold.items() if "ondemand" not in how} == no_sale


def test_the_page_counts_what_it_uses_and_what_it_leaves_out(payload):
    assert payload["latest_points"] <= payload["collected_points"] <= payload["history_points"]
    gone = payload["no_machine"]
    assert set(gone["by_provider"]) == {"AWS", "Azure", "GCP"}
    assert all(0 <= p["left_out"] < p["listed"] for p in gone["by_provider"].values())
    assert 0 < gone["example"]["there"] <= gone["example"]["priced"]
    shown = set(zip(*[[r[payload["model_region"]["cols"].index(c)]
                       for r in payload["model_region"]["rows"]] for c in ("provider", "gpu_model")]))
    assert not shown & {(p, m) for p, models in gone["unlisted"].items() for m in models}


def test_only_open_regions_reach_the_page(payload):
    table = pd.DataFrame(payload["regions"]["rows"], columns=payload["regions"]["cols"])
    geo = load_geo()
    full = geo[geo["region_type"] == "region"]
    known = set(zip(full["provider"], full["region"]))
    closed = {(p, r) for p, r in zip(geo["provider"], geo["region"])} - known
    assert not set(zip(table["provider"], table["region"])) & closed
