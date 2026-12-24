"""The SQL layer agrees with the published pages: cloud_market.db is cleaned by the pages' own
functions, and sql/analysis_queries.sql reproduces the pages' numbers."""
import re
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

import classes
import export_data
import fetch_azure
import fetch_gcp
import general as gen
import insights
import labels
from common import load_general, load_history

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sql"))
import build_db  # noqa: E402

LABEL_TO_ID = {c.label: c.id for c in classes.CLASSES}


def _queries() -> dict[int, str]:
    """The numbered statements of analysis_queries.sql ('-- 3. ...' starts query 3)."""
    out, buf, num = {}, [], 0
    for line in (ROOT / "sql" / "analysis_queries.sql").read_text(encoding="utf-8").splitlines():
        head = re.match(r"-- (\d+)\. ", line)
        if head and not buf:
            num = int(head[1])
        if line.startswith("--") or not line.strip():
            continue
        buf.append(line)
        if sqlite3.complete_statement("\n".join(buf)):
            out[num] = "\n".join(buf)
            buf = []
    return out


QUERIES = _queries()


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    if not build_db.PRICE_CSV.exists():
        pytest.skip("consolidated history not built")
    path = tmp_path_factory.mktemp("sql") / "cloud_market.db"
    build_db.build(path)
    con = sqlite3.connect(path)
    try:
        con.execute("SELECT ln(2.0)")
    except sqlite3.OperationalError:
        pytest.skip("this SQLite has no math functions (needs 3.35+)")
    yield con
    con.close()


def _run(con, num: int) -> pd.DataFrame:
    return pd.read_sql_query(QUERIES[num], con)


@pytest.fixture(scope="module")
def pages():
    history, general = load_history(), load_general()
    return {"history": history, "general": general,
            "classes": insights.latest_primary(classes.class_prices(history, general)),
            "cloud": gen.region_table(general, egress_gb=5000)}


def test_every_query_runs_and_finds_rows(db):
    assert sorted(QUERIES) == list(range(1, 11))
    for num in QUERIES:
        assert len(_run(db, num)), f"query {num} returned nothing"


def test_every_accelerator_the_tracker_can_name_has_a_vendor():
    """Trainium3 went into dim_gpu as "unknown" the day the tracker learned to read it."""
    lists = [labels.AWS_MODEL_PATTERNS, fetch_azure.GPU_MODEL_PATTERNS, fetch_gcp.MODEL_PATTERNS]
    named = {model for patterns in lists for _, model in patterns}
    named |= {model for model, _ in labels.AWS_CUSTOM_SILICON.values()}
    named |= set(labels.AWS_FAMILY_FIRST.values()) | set(labels.AWS_FAMILY_MODEL.values())
    assert named - set(build_db.GPU_VENDOR) == set()


def test_the_database_holds_what_the_pages_analyse(db, pages):
    kept = db.execute("SELECT COUNT(*) FROM fact_gpu_price WHERE NOT excluded").fetchone()[0]
    assert kept == len(pages["history"])


def test_like_for_like_floors_match_the_gpu_page(db, pages):
    sql = _run(db, 1)
    sql = sql.assign(class_id=sql["machine_class"].map(LABEL_TO_ID)).set_index(
        ["class_id", "provider"])["usd_per_gpu_hour"]
    c = pages["classes"]
    want = (c[c["price_type"] == "ondemand"].groupby(["class_id", "provider"])["price_per_gpu"]
            .min().round(2))
    assert sql.sort_index().to_dict() == want.sort_index().to_dict()


def test_price_index_matches_the_trends_page(db, pages):
    sql = _run(db, 2)
    want = insights.price_index(pages["history"])
    both = want.merge(sql, on=["provider", "price_type", "week_of"], how="outer",
                      indicator=True)
    assert (both["_merge"] == "both").all()
    assert (both["index"] - both["price_index"]).abs().max() < 0.011
    scored = both[both["matched_x"].notna()]
    assert (scored["matched_x"] == scored["matched_y"]).all()
    assert (scored["changed_x"] == scored["changed_y"]).all()


def test_gpu_regions_match_the_gpu_page(db):
    sql = _run(db, 4).groupby("provider")["gpu_regions"].sum().to_dict()
    payload = export_data.gpu_payload(pd.read_csv(build_db.PRICE_CSV), load_general())
    assert sql == {p: v["full_regions"] for p, v in payload["providers"].items()}


def test_egress_matches_the_cloud_costs_page(db, pages):
    sql = _run(db, 9).set_index(["provider", "region_code"])["usd_per_gb"]
    page = pages["cloud"].dropna(subset=["egress_per_gb"])
    want = page.set_index(["provider", "region"])["egress_per_gb"]
    assert len(sql) == len(want)
    diff = (sql.sort_index().to_numpy() - want.sort_index().to_numpy())
    assert abs(diff).max() < 6e-5


def test_vm_month_by_market_matches_the_cloud_costs_page(db, pages):
    sql = _run(db, 10).set_index("market")
    page = pages["cloud"].dropna(subset=["vm_ondemand", "market"])
    wide = (page.groupby(["market", "provider"])["vm_ondemand"].min().unstack("provider")
            .dropna() * 730).round(2)
    assert sorted(sql.index) == sorted(wide.index)
    for col, prov in (("aws_usd", "AWS"), ("azure_usd", "Azure"), ("google_usd", "GCP")):
        assert (sql[col].sort_index() - wide[prov].sort_index()).abs().max() < 0.006
