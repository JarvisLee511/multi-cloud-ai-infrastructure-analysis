"""The page shell: figures built in Python reach the browser as theme tokens, never colours."""
import json
import re

import plotly.graph_objects as go

import theme


def test_sentinel_colours_become_tokens():
    assert theme._token(theme.TOK["aws"]) == "@aws"
    assert theme._token(theme.rgba(theme.TOK["ink2"], 0.12)) == "@ink2/0.12"
    assert theme._token("#123456") == "#123456"                 # a real colour passes through
    assert theme._token("2026-07-01T00:00:00") == "2026-07-01"  # midnight dates lose the clock
    assert theme._token("2026-07-01T06:30:00") == "2026-07-01T06:30:00"


def test_fig_payload_is_plain_json_with_tokens_and_no_template():
    fig = go.Figure(go.Scatter(x=[1, 2, 3], y=[1.5, float("nan"), 2.0],
                               line=dict(color=theme.TOK["gcp"])))
    fig.update_layout(height=400, title="dropped: the pane carries the title")
    d = theme.fig_payload(fig)
    trace = d["data"][0]
    assert trace["line"]["color"] == "@gcp"
    assert trace["x"] == [1, 2, 3]
    assert trace["y"] == [1.5, None, 2.0]          # typed arrays decoded, NaN as null
    for key in ("template", "height", "title"):
        assert key not in d["layout"]
    json.dumps(d, allow_nan=False)


def test_data_script_cannot_close_its_own_tag():
    html = theme.data_script("x", {"s": "</script><b>"})
    assert html.count("</script>") == 1
    assert json.loads(html.split(">", 1)[1].rsplit("<", 1)[0].replace("<\\/", "</")) == {
        "s": "</script><b>"}


def test_rows_for_another_filter_choice_start_hidden():
    html = theme.stats([theme.stat("Developers", "1")], when="year=2024", hidden=True)
    assert 'data-when="year=2024"' in html and " hidden" in html
    assert " hidden" not in theme.stats([theme.stat("Developers", "1")], when="year=2025")


def test_fill_panel_stretches_its_chart():
    fig = go.Figure(go.Bar(x=["a"], y=[1]))
    html = theme.figure_panel(fig, title="T", fill=True)
    assert "panel--fill" in html and "chart--fill" in html
    assert "panel--fill" not in theme.figure_panel(fig, title="T")


def test_the_published_files_carry_no_tool_notes():
    """site.css shipped with the self-review notes of the design tool that drafted it."""
    files = [p for p in theme.DOCS_DIR.rglob("*") if p.suffix in {".html", ".css", ".js", ".md"}]
    notes = [p.name for p in files
             if re.search(r"hallmark|\bslop\b", p.read_text(encoding="utf-8"), re.I)]
    assert len(files) > 10 and notes == []
