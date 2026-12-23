"""Collection must survive what actually went wrong: a rate-limited API (Azure, 2026-12-01
and 12-08), a provider that fails on Monday, and scheduled runs that start hours late."""
import datetime as dt

import pandas as pd
import pytest
import requests

import collection_plan
import common
import fetch_azure
import run_all
from test_gates import COLS, _healthy

# --------------------------------------------------------------------------- planning


def _files(tmp_path, names):
    for n in names:
        (tmp_path / n).write_text("x")
    return {d: tmp_path for d in ("aws", "azure", "gcp")}


def test_monday_collects_everything(tmp_path):
    datasets = _files(tmp_path, ["2026-12-21_aws.csv", "2026-12-21_azure.csv", "2026-12-21_gcp.csv"])
    assert collection_plan.missing(dt.date(2026, 12, 28), datasets) == ["aws", "azure", "gcp"]


def test_midweek_collects_only_the_failed_provider(tmp_path):
    datasets = _files(tmp_path, ["2026-12-08_aws.csv", "2026-12-08_gcp.csv",
                                 "2026-12-01_azure.csv"])
    # Tuesday 2026-12-08 run lost Azure; Wednesday's run should fetch Azure alone.
    assert collection_plan.missing(dt.date(2026, 12, 9), datasets) == ["azure"]


def test_complete_week_needs_nothing_until_next_monday(tmp_path):
    datasets = _files(tmp_path, ["2026-12-15_aws.csv", "2026-12-15_azure.csv", "2026-12-16_gcp.csv"])
    assert collection_plan.missing(dt.date(2026, 12, 20), datasets) == []   # Sunday
    assert collection_plan.missing(dt.date(2026, 12, 21), datasets) == ["aws", "azure", "gcp"]


def test_general_file_does_not_count_as_gpu_prices(tmp_path):
    datasets = _files(tmp_path, ["2026-12-21_aws.csv", "2026-12-21_azure.csv",
                                 "2026-12-21_gcp-general.csv"])
    assert collection_plan.missing(dt.date(2026, 12, 22), datasets) == ["gcp"]


def test_general_datasets_are_planned_on_their_own(tmp_path):
    for n in ["2026-12-21_aws-general.csv", "2026-12-21_gcp-general.csv"]:
        (tmp_path / n).write_text("x")
    datasets = {d: tmp_path for d in ("aws-general", "azure-general", "gcp-general")}
    assert collection_plan.missing(dt.date(2026, 12, 22), datasets) == ["azure-general"]


def test_every_planned_dataset_has_a_fetcher():
    assert set(collection_plan.DATASETS) == set(run_all.FETCHERS)


def test_resolve_accepts_lists_and_rejects_typos(tmp_path):
    datasets = _files(tmp_path, [])
    assert collection_plan.resolve("azure, gcp", dt.date(2026, 12, 22), datasets) == ["azure", "gcp"]
    assert collection_plan.resolve("all", dt.date(2026, 12, 22), datasets) == ["aws", "azure", "gcp"]
    with pytest.raises(SystemExit):
        collection_plan.resolve("azrue", dt.date(2026, 12, 22), datasets)


# --------------------------------------------------------------------------- HTTP retries


class _Resp:
    def __init__(self, status, headers=None, payload=None):
        self.status_code = status
        self.headers = headers or {}
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


def test_rate_limit_is_waited_out_and_retried(monkeypatch):
    replies = iter([_Resp(429, {"x-ms-ratelimit-retailPrices-retry-after": "60"}),
                    _Resp(200, payload={"ok": True})])
    monkeypatch.setattr(common.requests, "get", lambda *a, **k: next(replies))
    waits = []
    resp = common.http_get("https://example", sleep=waits.append, label="t")
    assert resp.json() == {"ok": True}
    assert len(waits) == 1 and 61 <= waits[0] <= 63   # the API's 60 s, plus margin


def test_persistent_failure_still_raises(monkeypatch):
    monkeypatch.setattr(common.requests, "get", lambda *a, **k: _Resp(503))
    with pytest.raises(requests.HTTPError):
        common.http_get("https://example", attempts=3, sleep=lambda s: None)


def test_client_errors_are_not_retried(monkeypatch):
    calls = []

    def get(*a, **k):
        calls.append(1)
        return _Resp(403)

    monkeypatch.setattr(common.requests, "get", get)
    with pytest.raises(requests.HTTPError):
        common.http_get("https://example", sleep=lambda s: None)
    assert len(calls) == 1


def test_azure_pauses_when_its_budget_is_spent():
    waits = []
    spent = _Resp(200, {fetch_azure.REMAINING_HEADER: "1", fetch_azure.RETRY_AFTER_HEADER: "60"})
    plenty = _Resp(200, {fetch_azure.REMAINING_HEADER: "8"})
    assert fetch_azure.pace(spent, sleep=waits.append) == 61
    assert fetch_azure.pace(plenty, sleep=waits.append) == 0
    assert waits == [61]


# --------------------------------------------------------------------------- weeks


def test_week_of_is_the_monday():
    assert common.week_of("2026-12-08") == "2026-12-07"   # a Tuesday
    assert common.week_of("2026-12-21") == "2026-12-21"   # a Monday
    assert common.week_of("2026-12-27") == "2026-12-21"   # a Sunday


def test_weekly_keeps_the_first_collection_of_each_week():
    rows = [("2026-07-27", "AWS", "r", "s", "T4", 1.0, "ondemand", 1.0, 1.0, "x"),
            ("2026-07-30", "AWS", "r", "s", "T4", 1.0, "ondemand", 2.0, 2.0, "x"),
            ("2026-07-30", "Azure", "r", "s", "T4", 1.0, "ondemand", 3.0, 3.0, "x")]
    wk = common.weekly(pd.DataFrame(rows, columns=COLS))
    assert sorted(zip(wk["provider"], wk["snapshot_date"])) == [
        ("AWS", "2026-07-27"), ("Azure", "2026-07-30")]
    assert set(wk["week_of"]) == {"2026-07-27"}


def test_latest_keeps_a_provider_whose_fetch_failed_this_week():
    rows = [("2026-11-24", "Azure", "r", "s", "T4", 1.0, "ondemand", 1.0, 1.0, "x"),
            ("2026-12-01", "AWS", "r", "s", "T4", 1.0, "ondemand", 1.0, 1.0, "x")]
    lat = common.latest(pd.DataFrame(rows, columns=COLS))
    assert dict(zip(lat["provider"], lat["week_of"])) == {"AWS": "2026-11-30",
                                                           "Azure": "2026-11-23"}


def test_catch_up_later_in_the_week_passes_the_gates():
    monday = _healthy("2026-12-07")
    monday = monday[monday["provider"] != "Azure"]
    tuesday_azure = _healthy("2026-12-09")
    tuesday_azure = tuesday_azure[tuesday_azure["provider"] == "Azure"]
    before = run_all.validate(monday)
    assert any("Azure: 0 rows" in p for p in before)
    assert run_all.validate(pd.concat([monday, tuesday_azure], ignore_index=True)) == []


def test_general_gate_flags_a_thin_snapshot():
    rows = [("2026-12-21", "Azure", f"r{i}", "vm", "Standard_D4s_v5", "ondemand", "hour", 0,
             0.2, "x") for i in range(5)]
    general = pd.DataFrame(rows, columns=common.GENERAL_SCHEMA)
    problems = run_all.validate_general(general)
    assert any("Azure general: vm priced in 5 regions" in p for p in problems)
    assert run_all.validate_general(None) == []
