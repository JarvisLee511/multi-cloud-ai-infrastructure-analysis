"""The regional page says what its sources say. Until 2026-12-24 it had Azure "closing the gap"
with AWS in Germany and the UK, which its own survey data contradicts, and one analyst share
copied from the wrong quarter."""
import re

import pandas as pd

import build_regional_report as rr

SHARES = pd.read_csv(rr.REG_DIR / "analyst_regional_share.csv")
COUNTRIES = pd.read_csv(rr.REG_DIR / "so_cloud_adoption_by_country.csv")
REGIONS = pd.read_csv(rr.REG_DIR / "so_cloud_adoption_by_region.csv")


def test_no_market_is_shared_out_beyond_100_percent():
    """Baidu's 2021 Q3 share read 8.8%, its 2019 Q4 figure; the five shares then came to 100.6."""
    total = SHARES.groupby(["firm", "region", "period"])["share_pct"].sum()
    assert total.max() <= 100.0 + 1e-9, total[total > 100]


def test_every_share_names_its_source():
    assert SHARES["source_url"].str.startswith("https://").all()


def test_a_lead_is_called_clear_only_beyond_sampling_error():
    d = pd.DataFrame({"country": ["wide", "narrow", "behind"], "respondents": [200, 200, 200],
                      "azure_pct": [50.0, 32.0, 20.0], "aws_pct": [20.0, 30.0, 45.0]})
    assert rr.azure_ahead(d) == (["wide"], ["narrow"])


def test_the_survey_sentence_matches_the_survey():
    en, zh = rr.developers(REGIONS, COUNTRIES)
    year = COUNTRIES["year"].max()
    d = COUNTRIES[COUNTRIES["year"] == year]
    ahead = d.loc[d["azure_pct"] > d["aws_pct"], "country"]
    text = " ".join(en.split())
    assert f"in {len(d) - len(ahead)} of the {len(d)} countries" in text
    assert all(country in text for country in ahead)
    assert not {"Germany", "United Kingdom"} & set(ahead) and "Germany" not in text
    shown = d.set_index("country")
    for country in ("India", "Brazil"):
        assert f"{shown.at[country, 'gcp_pct']:.0f}% in {country}" in text
    assert re.findall(r"\d+%", text) == re.findall(r"\d+%", zh)     # both languages, same numbers
