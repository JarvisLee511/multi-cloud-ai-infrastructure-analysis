"""The README's live numbers are rewritten in place from the page data each run, and nothing
else in the README is."""
import build_report as br

G = {
    "history_points": 144589, "weeks": 28, "first_week": "2026-06-08",
    "newest_week": "2026-12-21", "collected_points": 6718, "latest_points": 6079,
    "providers": {"AWS": {"full_regions": 30}, "Azure": {"full_regions": 55},
                  "GCP": {"full_regions": 46}},
    "class_prices": {
        "cols": ["class_id", "provider", "region", "price_type", "price_per_gpu"],
        "rows": [["8x-h100", "Azure", "eastus", "ondemand", 12.29],
                 ["8x-h100", "AWS", "us-east-2", "ondemand", 7.10],
                 ["8x-h100", "AWS", "us-east-1", "ondemand", 6.88],
                 ["8x-h100", "GCP", "us-central1", "ondemand", 10.9791],
                 ["8x-h100", "GCP", "us-central1", "spot", 3.00],   # spot is not on-demand
                 ["1x-h100", "AWS", "us-east-1", "ondemand", 1.00]]},  # another class
}


def test_facts_come_from_the_page_data():
    f = br.readme_facts(G)
    assert f["history"] == ("**144,589 price points across 28 weekly snapshots** "
                            "(weeks of 2026-06-08 to 2026-12-21)")
    assert f["week"] == ("6,718 price points, 6,079 of them used in the comparisons, across "
                         "131 full regions")
    assert f["h100"] == ("$6.88 per GPU-hour at AWS, $10.98 at Google Cloud and $12.29 at Azure "
                         "(week of 2026-12-21)")


def test_no_h100_fact_without_an_on_demand_node_price():
    g = {**G, "class_prices": {"cols": G["class_prices"]["cols"], "rows": []}}
    assert "h100" not in br.readme_facts(g)


def test_the_readme_markers_sit_mid_line():
    """A line that starts with an HTML comment is an HTML block to GitHub, so the Markdown in it
    is not rendered (the bold figure showed as **144,589 ...**)."""
    text = (br.REPO_ROOT / "README.md").read_text(encoding="utf-8")
    keys = br._FACT.findall(text)
    assert {k for _, k, _, _ in keys} == {"history", "week", "h100"}
    assert not [ln for ln in text.splitlines() if ln.lstrip().startswith("<!-- fact:")]


def test_only_the_marked_spans_change(tmp_path):
    p = tmp_path / "README.md"
    p.write_bytes(b"# T\r\nkeep <!-- fact:week -->old<!-- /fact --> and "
                  b"<!-- fact:other -->stays<!-- /fact -->\r\n")
    assert br.update_readme(p, {"week": "new"})
    assert p.read_bytes() == (b"# T\r\nkeep <!-- fact:week -->new<!-- /fact --> and "
                              b"<!-- fact:other -->stays<!-- /fact -->\r\n")
    assert not br.update_readme(p, {"week": "new"})          # nothing new: file left alone
    assert not br.update_readme(tmp_path / "missing.md", {"week": "x"})
