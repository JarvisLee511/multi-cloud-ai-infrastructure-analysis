"""Every page reads in English or in Traditional Chinese as written in Taiwan (i18n.py, theme.py).

These guard the two halves staying in step, the Chinese staying Taiwanese (no mainland terms,
no simplified characters), and no English sentence slipping onto a page without its Chinese."""
import json
import re
from html.parser import HTMLParser

import plotly.graph_objects as go
import pytest

import i18n
import theme
from common import DOCS_DIR, REPO_ROOT

PAGES = sorted(DOCS_DIR.glob("*.html"))
ZH = i18n.ZH


def test_bi_writes_both_languages():
    assert theme.bi("Price", "價格") == f'<span lang="en">Price</span><span lang="{ZH}">價格</span>'


def test_chinese_wrapped_in_the_source_shows_no_stray_space():
    out = theme.bi("x", "假設事前趨勢\n會一直維持，而 Microsoft\n在 2026Q2 之後\n（見上方）不再\nAWS 報導，\nAzure 則否")
    assert out.endswith(f'<span lang="{ZH}">假設事前趨勢會一直維持，而 Microsoft 在 2026Q2 之後'
                        "（見上方）不再 AWS 報導，Azure 則否</span>")


def test_attr_keeps_the_chinese_beside_the_english_escaped():
    out = theme.attr("aria-label", 'Say "hi"', "說「嗨」")
    assert out == ' aria-label="Say &quot;hi&quot;" data-zh-aria-label="說「嗨」"'


def test_tr_returns_the_english_and_refuses_a_second_translation():
    assert theme.tr("test-only: index", "測試：指數") == "test-only: index"
    assert theme.tr("test-only: index", "測試：指數") == "test-only: index"   # same pair is fine
    with pytest.raises(ValueError):
        theme.tr("test-only: index", "測試：索引")


def test_fig_payload_ships_the_chinese_of_its_texts_but_not_of_trace_meta():
    fig = go.Figure(go.Bar(x=["Europe", "Asia"], y=[1, 2], name=theme.tr("test-only: share", "測試：占比"),
                           meta={"provider": "AWS", "continent": "Oceania"}))
    fig.update_layout(meta={"xlabel": theme.tr("test-only: region", "測試：區域")})
    zh = theme.fig_payload(fig)["zh"]
    assert zh["test-only: share"] == "測試：占比"
    assert zh["Europe"] == "歐洲" and zh["Asia"] == "亞洲"       # categories are translated
    assert zh["test-only: region"] == "測試：區域"                # so is the table's x label
    assert "Oceania" not in zh                                   # the page filter matches meta


def test_class_labels_translate_their_suffix_only():
    assert i18n.class_label_zh("8x H100 training node") == "8x H100 訓練節點"
    assert i18n.class_label_zh("1x L4 inference VM") == "1x L4 推論 VM"
    assert i18n.class_label_zh("8x A100 80GB node") == "8x A100 80GB 節點"


def test_every_place_name_in_the_data_has_a_chinese_name():
    import pandas as pd
    so = pd.read_csv(REPO_ROOT / "data" / "regional" / "so_cloud_adoption_by_country.csv")
    regions = pd.read_csv(REPO_ROOT / "data" / "regional" / "so_cloud_adoption_by_region.csv")
    names = set(so["country"]) | set(regions["region"]) | set(i18n.CONTINENTS)
    assert sorted(n for n in names if n not in i18n.GEO_ZH) == []


# --------------------------------------------------------------------------- the built pages


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_page_pairs_every_english_text_with_chinese(page):
    html = page.read_text(encoding="utf-8")
    assert html.count('<span lang="en">') == html.count(f'<span lang="{ZH}">') > 0
    assert re.search(r'<title data-zh-text="[^"]+">', html)
    for name, value in re.findall(r'data-zh-([a-z-]+)="([^"]*)"', html):
        assert value.strip(), f"empty Chinese for {name} on {page.name}"


class _English(HTMLParser):
    """Text outside any lang="en" / lang="zh-Hant-TW" span: names, codes and numbers are fine
    there, an English sentence is not (it would show untranslated in Chinese)."""
    SKIP = {"script", "style", "code", "kbd", "time", "title"}
    VOID = {"meta", "link", "input", "br", "img", "wbr", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, bool]] = []
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        a = dict(attrs)
        marked = ("lang" in a and tag != "html" or "data-zh-text" in a or tag in self.SKIP
                  or "ticker" in (a.get("class") or ""))
        self.stack.append((tag, marked))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if any(marked for _, marked in self.stack):
            return
        words = re.findall(r"[A-Za-z]{2,}", data)
        if len(words) >= 3:
            self.found.append(" ".join(data.split()))


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_no_english_sentence_is_left_untranslated(page):
    parser = _English()
    parser.feed(page.read_text(encoding="utf-8"))
    assert parser.found == []


# --------------------------------------------------------------------------- Taiwan usage

MAINLAND = [
    "數據庫", "信息", "默認", "質量", "網絡", "視頻", "軟件", "屏幕", "鏈接", "菜單", "加載", "搜索",
    "回歸", "方差", "置信區間", "柱狀圖", "散點圖", "增長", "服務器", "內存", "程序", "用戶", "運行",
    "設置", "支持", "交互", "導航", "窗口", "滑塊", "重置", "模塊", "樣本量", "雲計算", "帶寬", "視圖",
    "實時", "智能", "芯片", "同比", "環比", "份額", "谷歌", "意大利", "澳大利亞", "卡塔爾", "沙特",
    "按需", "競價", "實例", "地域", "文檔", "獲取", "調用", "總結", "優化器",
]
# Characters that exist only in simplified Chinese (or, like 内 and 别, only outside Taiwan).
SIMPLIFIED = set(
    "们这个来时为说国对发会过还业产网数据价务区场级览统计际应实测试关动开单帮导选项页显点击设"
    "储资预报图欧亚东乐买卖亿币额费汇总线视频软层组织协议链载录态势构环节约观边远运进择问题间队"
    "阶阴阳读语词译论证认识让许访询请谁调谈货贵质购赢赛车转轮轻较辆辑输达迁连迟递逻遥邮钟钢钱"
    "铁银锁门闭闲闻陆陈险随隐难雾电韩须顶领风飞马验鱼鸡麦黄齐龙与两并从众优侧内别户争决况凭则"
    "刚创删历压厂县参双变吗启员响团围圆坏块坚着么见现规觉")
CJK = re.compile(r"[\u3400-\u9fff]+")
SOURCES = (sorted((REPO_ROOT / "pricing_tracker").glob("*.py"))
           + sorted((DOCS_DIR / "assets").glob("*.js")) + PAGES)


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_chinese_is_written_the_taiwan_way(path):
    runs = CJK.findall(path.read_text(encoding="utf-8"))
    assert [w for w in MAINLAND if any(w in r for r in runs)] == []
    assert sorted({c for r in runs for c in r if c in SIMPLIFIED}) == []


# Taiwan typesetting puts full-width ，：；（）！？ in Chinese text. Placeholders (%{y:,.0f}, ${x})
# and markup are not text; 1,000 and 12:30 keep their ASCII marks; so does an English aside in
# parentheses, such as a name, when no Chinese character touches the parentheses.
MARKUP = re.compile(r"%\{[^}]*\}|\$\{[^}]*\}|<[^<>]*>")
WIDE = re.compile(r"[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]")


def half_width_marks(text):
    t = MARKUP.sub(" ", text)
    found = []
    for m in re.finditer(r"[,;:!?()]", t):
        i, c = m.start(), m.group()
        before, after = t[i - 1:i], t[i + 1:i + 2]
        if c in ",:" and before.isdigit() and after.isdigit():
            continue
        if c in "()!?" and not (WIDE.match(before) or WIDE.match(after)):
            continue
        found.append(t[max(0, i - 10):i + 10])
    return found


class _Chinese(HTMLParser):
    """The text of every Chinese span (child elements included), the Chinese attribute values,
    and the Chinese side of every figure's translation map."""
    VOID = {"meta", "link", "input", "br", "img", "wbr", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, bool, bool]] = []   # tag, opens a Chinese span, skipped
        self.texts: list[str] = []
        self.open: list[list[str]] = []
        self.fig: list[str] = []
        self.in_fig = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.texts += [v for k, v in a.items() if k.startswith("data-zh-") and v]
        if tag in self.VOID:
            return
        zh = a.get("lang") == ZH
        if zh:
            self.open.append([])
        self.in_fig = tag == "script" and "data-fig-for" in a
        self.stack.append((tag, zh, tag in ("code", "kbd", "style", "script")))

    def handle_endtag(self, tag):
        while self.stack:
            t, zh, _ = self.stack.pop()
            if zh:
                self.texts.append("".join(self.open.pop()))
            if t == tag:
                break

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] == "script":
            if self.in_fig:
                self.fig.append(data)
        elif self.open and not any(skip for _, _, skip in self.stack):
            for buf in self.open:
                buf.append(data)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_chinese_on_the_page_uses_full_width_punctuation(page):
    parser = _Chinese()
    parser.feed(page.read_text(encoding="utf-8"))
    texts = parser.texts + [v for f in parser.fig for v in json.loads(f).get("zh", {}).values()]
    assert texts and [h for t in texts if WIDE.search(t) for h in half_width_marks(t)] == []


LITERAL = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\]|\\.)*`')


@pytest.mark.parametrize("path", sorted((DOCS_DIR / "assets").glob("*.js")), ids=lambda p: p.name)
def test_chinese_in_the_scripts_uses_full_width_punctuation(path):
    literals = [m.group()[1:-1] for m in LITERAL.finditer(path.read_text(encoding="utf-8"))]
    assert [h for s in literals if CJK.search(s) for h in half_width_marks(s)] == []
