"""The JSON the dashboards render from (docs/data/*.json): its shape and the invariants the
pages rely on. The browser recomputes nothing these files do not carry."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import export_data as ex
from common import GENERAL_SCHEMA, load_general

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
