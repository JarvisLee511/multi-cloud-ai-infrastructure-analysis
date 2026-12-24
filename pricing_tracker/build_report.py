"""Build the three pricing dashboards (docs/index.html, trends.html, cloud.html) and LATEST.md.

The dashboards are drawn in the browser from docs/data/gpu.json and cloud.json, which
export_data.py writes from the same functions the tests pin down; this module writes those
files, then the page around them: the filter row, the panes, and the methodology notes that
say how each comparison is made. LATEST.md is the plain-text summary for the repository, and
the README's few live numbers are refreshed in place from the same data.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from common import (DOCS_DIR, IMPLAUSIBLE, REPO_ROOT, audited, compared,
                    latest as latest_by_provider, load_general)
import classes
import export_data
import insights
import regions
import theme
from i18n import geo_zh
from theme import attr, bi, chart_label, esc, panel

FLAGSHIP_ORDER = [
    "GB300", "GB200", "B300", "B200", "H200", "H100", "MI300X", "A100-80GB", "A100",
    "RTX PRO 6000", "RTX PRO 4500", "L40S", "L4", "A10G", "A10", "T4", "V100",
]
ON_DEMAND = bi("On-demand", "隨需")
PRICE = bi("Price", "價格")


def _chart(cid: str, label: tuple[str, str], size: str = "") -> str:
    cls = "chart" + (f" chart--{size}" if size else "")
    return f'<div class="{cls}" id="{cid}" role="img"{chart_label(label)}></div>'


def _seg(gid: str, label: str, options: list[tuple[str, str]]) -> str:
    """A segmented control; label and option names are HTML."""
    buttons = "".join(f'<button type="button" data-value="{v}" aria-pressed="{str(i == 0).lower()}">'
                      f'{n}</button>' for i, (v, n) in enumerate(options))
    return (f'<div class="field"><span class="field__label" id="{gid}-l">{label}</span>'
            f'<div class="seg" id="{gid}" role="group" aria-labelledby="{gid}-l">{buttons}</div></div>')


def _select(sid: str, label: str, options: list[tuple[str, str, str]]) -> str:
    """A drop-down; options are (value, english, chinese)."""
    opts = "".join(f'<option value="{esc(v)}" data-zh-text="{esc(zh)}">{esc(en)}</option>'
                   for v, en, zh in options)
    return (f'<label class="field"><span class="field__label">{label}</span>'
            f'<select id="{sid}">{opts}</select></label>')


def _continents(g: dict) -> list[tuple[str, str, str]]:
    cols = g["regions"]["cols"]
    i = cols.index("continent")
    return [(c, c, geo_zh(c)) for c in sorted({r[i] for r in g["regions"]["rows"] if r[i]})]


def _class_options(g: dict) -> list[tuple[str, str, str]]:
    return [(c["id"], c["label"], c["label_zh"]) for c in g["classes"]]


# --------------------------------------------------------------------------- notes


def _method_note(g: dict) -> str:
    n, first = g["excluded"], g["first_week"]
    excluded_en = (f" {n} price points across the history are excluded as implausible (under 5% "
                   "of the same week's median for that provider, GPU and price type); the raw "
                   "snapshots keep them." if n else "")
    excluded_zh = (f"歷史資料中有 {n} 筆價格因明顯不合理而排除（低於同一週、同一供應商、同一 GPU 與同一"
                   "價格類型中位數的 5%）；原始快照仍保留這些資料。" if n else "")
    skus = ", ".join(g["at_par"])
    par_en = (f" Azure lists Spot for {skus} at the full pay-as-you-go price in every region; that "
              "is no discount, so those listings are left out of every spot comparison."
              if g["at_par"] else "")
    par_zh = (f"Azure 在每個區域都以完整的隨用隨付價格列出 {'、'.join(g['at_par'])} 的 Spot，等於沒有"
              "折扣，因此這些項目不列入任何 Spot 比較。" if g["at_par"] else "")
    ex, gone = g["no_machine"]["example"], g["no_machine"]["by_provider"]
    priced_en = (f": this week the {ex['model']} in {ex['priced']} full regions, of which "
                 f"{ex['there']} have one" if ex else "")
    priced_zh = (f"：本週目錄在 {ex['priced']} 個正式區域列出 {ex['model']} 的價格，實際有這款機器的只有 "
                 f"{ex['there']} 個" if ex else "")
    names = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
    share = [(names[p], v["left_out"], v["listed"]) for p, v in gone.items()]
    left_en = ", ".join(f"{k:,} of {n:,} at {p}" for p, k, n in share)
    left_zh = "、".join(f"{p} {n:,} 筆中的 {k:,} 筆" for p, k, n in share)
    none = [(names[p], models) for p, models in g["no_machine"]["unlisted"].items()]
    none_en = (" and ".join(f"{p}'s {' and '.join(m)} machines" for p, m in none)
               + " are on none of these lists, so their prices stay in the dataset and off this "
               "page. " if none else "")
    none_zh = ("、".join(f"{p} 的 {' 與 '.join(m)} 機器" for p, m in none)
               + "不在上述任何一份清單裡，因此價格只留在資料集，不列入本頁。" if none else "")
    return f"""<div class="note"><h2>{bi("How prices are collected and compared", "價格怎麼收集、怎麼比較")}</h2>
<p>{bi(f"Azure comes from the public Retail Prices API (pay-as-you-go and Spot, Linux), AWS from the Vantage mirror of the official Price List (on-demand and spot, Linux) and Google Cloud from the Cloud Billing Catalog API (on-demand and preemptible), re-collected every week since {first}.",
       f"Azure 取自公開的 Retail Prices API（隨用隨付與 Spot，Linux），AWS 取自 Vantage 鏡像的官方 Price List（隨需與 Spot，Linux），Google Cloud 取自 Cloud Billing Catalog API（隨需與先占），自 {first} 起每週重新收集。")}</p>
<p>{bi("<b>Like for like.</b> AWS and Azure sell whole GPU machines, while Google bills the GPU, the host's vCPUs and RAM, and the Local SSD that comes attached to its larger machines separately. Each machine class names the machine a buyer would pick at each cloud and prices it complete: instance price per GPU at AWS and Azure, and at Google the GPU plus the vCPUs, RAM and Local SSD of the matching machine type at the region's rates (collected from 2026-12-23; earlier weeks reuse those rates). The pane at the bottom still divides each provider's own SKUs, so Google's bars there leave the host out.",
       "<b>同級比較。</b>AWS 與 Azure 以整台 GPU 機器計價，Google 則把 GPU、主機的 vCPU 與記憶體，以及大型機器內附的本機 SSD 分開收費。每個機型都指定買家在各家會挑的那台機器，並以整台機器計價：AWS 與 Azure 用執行個體價格除以 GPU 數；Google 則是 GPU 加上對應機器類型的 vCPU、記憶體與本機 SSD，按該區域的費率計算（自 2026-12-23 起收集，先前各週沿用這組費率）。最下方的面板仍是各家自家 SKU 直接相除，因此那裡的 Google 長條不含主機。")}</p>
<p>{bi(f"<b>Priced is not always sold.</b> A price list does not say where a machine can be started. Google prices a GPU by pricing location, and every region under the location carries the price whether or not the machine is there{priced_en}. Azure prices sizes in regions where Microsoft's own availability table has none, and its list, like AWS's, still carries machines that have been withdrawn. So a price counts only where that week's list of machines has one. For Google and most AWS regions the list is SkyPilot's public catalog, built by asking each cloud's own API; for the other AWS regions it is AWS's page of instance types by Region; for Azure it is Microsoft's table of product availability by region, less the series past their retirement date. {none_en}Of this week's prices in full regions, the rule leaves out {left_en}. None of this promises capacity on a given day.",
       f"<b>有標價不一定有販售。</b>價目表不會說明哪裡真的開得了機器。Google 依計價地點為 GPU 定價，同一地點底下的每個區域都會帶有這個價格，不論當地有沒有那款機器{priced_zh}。Azure 會在微軟自家供應表沒有該機型的區域列出價格，而且和 AWS 一樣，價目表裡還留著已經停止供應的機器。因此，價格只有在當週的機器清單顯示該區域確實有這款機器時才計入。Google 與大部分 AWS 區域採用 SkyPilot 的公開目錄，內容直接向各雲端的 API 查詢而得；其餘 AWS 區域採用 AWS 文件中的各區域執行個體類型頁面；Azure 採用微軟公開的各區域產品供應表，並扣除已過退役日的系列。{none_zh}以本週正式區域的價格來說，依這個規則排除的有 {left_zh}。以上都不保證當天一定有容量。")}</p>
<p>{bi("<b>On demand, or not.</b> Google has no on-demand sale of its H200 and B200 machines, or of A3 High machines with fewer than eight H100s: they start at Spot or through its Dynamic Workload Scheduler, capacity you queue for or book for a fixed window, and the H200 and B200 also against a reservation. None of these is shown as on-demand.",
       "<b>不是每一種都能隨需購買。</b>Google 的 H200 與 B200 機器，以及少於八張 H100 的 A3 High 機器，都沒有隨需販售：只能用 Spot，或透過 Dynamic Workload Scheduler（需要排隊或預約固定時段的運算容量），H200 與 B200 還可以用預留。這些價格都不會列為隨需。")}</p>
<p>{bi(f"<b>Markets and regions.</b> A market is a country, with the United States split into East, Central and West. Only full commercial regions count: AWS Local and Wavelength Zones, Azure edge and Extended Zones, government clouds, and the region codes Azure and Google price without listing them as open are in the dataset but not on this page. Same-metro dots on the map are nudged apart so all three clouds stay visible.{par_en} List prices only: negotiated and committed-use discounts are not reflected.{excluded_en}",
       f"<b>市場與區域。</b>一個市場就是一個國家，美國再拆成東部、中部與西部。只計入正式的商用區域：AWS 的 Local Zone 與 Wavelength Zone、Azure 的 Edge Zone 與 Extended Zone、政府雲，以及 Azure 與 Google 有標價卻沒有列為已開放的區域代碼，都留在資料集裡，但不列入本頁。地圖上同一都會區的圓點會稍微錯開，讓三家都看得到。{par_zh}這裡只有牌價，不含議價與承諾使用折扣。{excluded_zh}")}</p>
</div>"""


CORRECTIONS = f"""<div class="note"><h2>{bi("Corrections, November and December 2026", "2026 年 11 月與 12 月的更正")}</h2>
<p>{bi("Until the 2026-11-02 snapshot the tracker counted Google's DWS prices as on-demand, which made Google look like the cheapest cloud for H100, H200 and B200. Its real on-demand H100 floor on 2026-11-02 was $9.80 per GPU-hour, not $4.20, against $6.88 at AWS and $6.98 at Azure: the most expensive of the three, not the cheapest. Every snapshot has been re-labelled from the SKU descriptions.",
       "在 2026-11-02 的快照之前，追蹤器把 Google 的 DWS 價格當成隨需價格，讓 Google 看起來是 H100、H200 與 B200 最便宜的雲端。2026-11-02 當週，Google 隨需 H100 的實際最低價是每 GPU 小時 $9.80，而不是 $4.20；同期 AWS 為 $6.88、Azure 為 $6.98，所以 Google 其實是三家最貴，而不是最便宜。所有快照都已依 SKU 說明重新標記。")}</p>
<p>{bi("AWS's Trainium and Inferentia chips are missing from 2026-07-13 to 2026-11-02 because the upstream dataset stopped counting them as accelerators; they are now counted from the instance family. There is no snapshot for the week of 2026-10-05: the scheduled run never started. Azure is missing for the weeks of 2026-11-30 and 2026-12-07: its price API rate-limited the run (HTTP 429) and nothing retried. The tracker now waits out rate limits, and a daily run collects any provider still missing for the week.",
       "AWS 的 Trainium 與 Inferentia 晶片在 2026-07-13 至 2026-11-02 之間缺漏，因為上游資料集不再把它們算作加速器；現在改依執行個體系列判定。2026-10-05 當週沒有快照，因為那次排程根本沒有啟動。2026-11-30 與 2026-12-07 兩週缺少 Azure：它的價格 API 對抓取做了速率限制（HTTP 429），而當時沒有重試機制。追蹤器現在會等速率限制解除再繼續，並每天執行一次，補收當週仍缺的供應商。")}</p>
<p>{bi("Until 2026-12-23 the region counts included 67 AWS edge zones, the spot chart had no Google bars because Google files spot prices under different SKU names, and Google's GPU prices were compared without the host VM that AWS and Azure prices include.",
       "在 2026-12-23 之前，區域數量把 67 個 AWS 邊緣區域也算了進去；Spot 圖表沒有 Google 的長條，因為 Google 把 Spot 價格放在不同名稱的 SKU 底下；Google 的 GPU 價格比較時也沒有加上主機 VM，但 AWS 與 Azure 的價格都含主機。")}</p>
<p>{bi("A second audit on 2026-12-23 found five more, the first at all three clouds: a listed price counted as a sale, whether or not the region has the machine. At Google, regions without it set the Spot floors: the 8x A100 80GB read $0.60 per GPU-hour, where the cheapest region that has the machine charges $1.72. On Spot, AWS and not Google is cheapest for the A100, the L4 and the T4. At Azure, nine full regions counted as selling GPUs have none that can be started, and the K80, the MI25 and most M60 and V100 sizes were still counted after Microsoft had retired them. The same went for AWS's G2, G3, G4ad, P2 and P3 machines, which no commercial AWS region offers any more.",
       "2026-12-23 的第二次稽核又找到五個問題，第一個三家都有：只要有標價就算成有販售，不論該區域有沒有那款機器。在 Google，沒有這款機器的區域反而決定了 Spot 最低價：8x A100 80GB 顯示為每 GPU 小時 $0.60，但真正有這款機器的最便宜區域是 $1.72；以 Spot 來看，A100、L4 與 T4 最便宜的都是 AWS，不是 Google。在 Azure，有九個算成有賣 GPU 的正式區域其實沒有任何一款開得起來，而微軟早已讓 K80、MI25，以及大部分的 M60 與 V100 機型退役，先前仍照算。AWS 的 G2、G3、G4ad、P2 與 P3 機器也是同樣情況：目前已沒有任何商用區域提供。")}</p>
<p>{bi("The other four: Google's H200 and B200 machines and its smaller A3 High machines, none of which it sells on demand, were shown as on-demand offers. Its larger machines were priced without the Local SSD billed with them: the 8x H100 node was $10.98 per GPU-hour and is now $11.06. The A100s with 80 GB at AWS and Azure were filed with the 40 GB ones, so A100 Spot discounts mixed the two. And region codes that Azure and Google price without listing as open were counted as regions.",
       "其餘四個：Google 的 H200 與 B200 機器，以及較小的 A3 High 機器，都沒有隨需販售，先前卻列為隨需價格。Google 的大型機器少算了一併計費的本機 SSD：8x H100 節點原為每 GPU 小時 $10.98，更正後為 $11.06。AWS 與 Azure 的 80 GB 版 A100 原本和 40 GB 版歸在一起，A100 的 Spot 折扣因此混了兩種 GPU。另外，Azure 與 Google 有標價卻沒有列為已開放的區域代碼，先前也算成了區域。")}</p>
<p>{bi("Prices for the RTX PRO 6000 at Azure and Google, and for AWS's Trainium3, were not collected before the week of 2026-12-21, because the tracker did not know the names they are listed under, so their history starts there.",
       "Azure 與 Google 的 RTX PRO 6000，以及 AWS 的 Trainium3，價格都從 2026-12-21 當週才開始收集，因為追蹤器先前不認得價目表上的名稱，所以這部分的歷史從那一週開始。")}</p>
</div>"""


# --------------------------------------------------------------------------- GPU prices


def gpu_page(g: dict) -> str:
    conts = [("", "All continents", "全部洲別")] + _continents(g)
    filters = ('<div class="filters" role="group"'
               + attr("aria-label", "Filters for every pane below", "套用到下方所有面板的篩選條件") + ">"
               + _select("f-class", bi("Machine class", "機型"), _class_options(g))
               + _seg("f-type", PRICE, [("ondemand", ON_DEMAND), ("spot", "Spot")])
               + _select("f-cont", bi("Continent", "洲別"), conts) + "</div>")
    market = panel(
        bi("Price by market", "各市場價格"), '<div id="market-table"></div>',
        sub=f'<span id="market-sub">{bi("Loading prices…", "價格載入中…")}</span>', span=7,
        pid="p-market", table=False, cls="rows-2",
        foot=bi("Each cell is that cloud's cheapest full region in the market, per GPU-hour with "
                "the host included; a <b>+n</b> under it counts the other regions it sells from "
                "there. Select a market to find it on the map and in the premium strip.",
                "每格是該雲端在這個市場最便宜的正式區域，以每 GPU 小時計價、含主機；下方的 <b>+n</b> "
                "表示它在當地還有幾個區域也有販售。點選市場，地圖與溢價圖會標出它的位置。"))
    body = f"""{filters}
<section class="bento"{attr("aria-label", "Prices for the selected machine class", "所選機型的價格")}>
  <div class="stats span-12" id="kpis" aria-live="polite"></div>
  {market}
  {panel(bi("Where it is sold", "販售地點"),
         _chart("c-map", ("World map of the full regions that sell the selected machine, coloured by cloud",
                          "販售所選機型的正式區域世界地圖，依雲端著色"), "map"),
         sub=bi("Full regions selling the selected machine; hover a dot for its price.",
                "販售所選機型的正式區域；將游標移到圓點上可看價格。"), span=5, pid="p-map")}
  {panel(bi("Premium over the cheapest region", "相對最便宜區域的溢價"),
         _chart("c-premium", ("Each region's price above its cloud's cheapest region",
                              "各區域價格比該雲端最便宜的區域高多少"), "sm"),
         sub='<span id="premium-sub"></span>', span=5, pid="p-premium")}
  {panel(bi("Like for like, every class", "同級比較：所有機型"),
         _chart("c-classes", ("Cheapest price per GPU-hour for every machine class at each cloud",
                              "各雲端每個機型的每 GPU 小時最低價")),
         sub=bi("Cheapest full region per cloud for each reference machine, host included. The "
                "selected class is solid.",
                "各雲端每款參考機器最便宜的正式區域（含主機）。目前選取的機型以實色顯示。"),
         span=7, pid="p-classes")}
  {panel(bi("Spot discount", "Spot 折扣"),
         _chart("c-spot", ("Spot discount distribution by cloud for the selected accelerator",
                           "所選加速器在各雲端的 Spot 折扣分布")),
         sub='<span id="spot-sub"></span>', span=5, pid="p-spot",
         foot=bi("Each dot is one machine in one region, priced spot against the same machine on "
                 "demand.", "每個點代表某個區域裡的一款機器，以 Spot 價格對比同一機器的隨需價格。"))}
  {panel(bi("GPU by GPU, each cloud's own SKUs", "逐款 GPU：各雲端自家 SKU"),
         _chart("c-catalog", ("Cheapest price per GPU-hour for each GPU model at each cloud",
                              "各雲端每款 GPU 的每 GPU 小時最低價"), "lg"),
         sub=bi("The cheapest SKU and region per GPU model, divided by its GPU count. The table view "
                "adds AWS's own chips and the less common accelerators.",
                "每款 GPU 最便宜的 SKU 與區域，價格除以 GPU 數量。AWS 自研晶片與較少見的加速器列在表格"
                "檢視裡。"), span=12, pid="p-catalog",
         foot=bi("<b>Not like for like.</b> Google's GPU SKUs exclude the host VM that AWS and "
                 "Azure instance prices include; the class pane above prices whole machines.",
                 "<b>這張不是同級比較。</b>Google 的 GPU SKU 不含主機 VM，而 AWS 與 Azure 的執行個體"
                 "價格已包含；上方的機型比較才是以整台機器計價。"))}
</section>
<section class="notes"{attr("aria-label", "Method and corrections", "方法與更正")}>{_method_note(g)}{CORRECTIONS}</section>"""
    full = sum(p["full_regions"] for p in g["providers"].values())
    newest, first, weeks, n = g["newest_week"], g["first_week"], g["weeks"], g["latest_points"]
    return theme.page(
        slug="index.html",
        title=("GPU Cloud Prices by Region: AWS, Azure and Google Cloud",
               "各區域 GPU 雲端價格：AWS、Azure 與 Google Cloud"),
        description=(f"Like-for-like GPU prices across AWS, Azure and Google Cloud in {full} full "
                     f"regions, re-collected weekly. Latest: week of {newest}.",
                     f"AWS、Azure 與 Google Cloud 在 {full} 個正式區域的 GPU 同級比價，每週重新收集。"
                     f"最新資料：{newest} 當週。"),
        headline=bi("What an hour of GPU costs, region by region", "GPU 一小時多少錢：逐區比價"),
        lede=bi("The same machine priced at all three clouds, host VM included, in every market "
                "they sell it. Pick a machine class; every pane below follows.",
                "同一款機器在三家雲端的價格（含主機 VM），涵蓋所有有販售的市場。選一個機型，下方每個"
                "面板都會跟著切換。"),
        meta=bi(f"{n:,} GPU prices this week · {full} full regions · {weeks} weeks of history "
                f"since {first}",
                f"本週 {n:,} 筆 GPU 價格 · {full} 個正式區域 · 自 {first} 起共 {weeks} 週歷史"),
        body=body, scripts=("gpu.js",))


# --------------------------------------------------------------------------- trends


def trends_page(g: dict) -> str:
    models = [("all", "All accelerators", "所有加速器")] + [(m, m, m) for m in insights.INDEX_MODELS]
    idx_filters = ('<div class="filters" role="group"'
                   + attr("aria-label", "Filters for the price index", "價格指數的篩選條件") + ">"
                   + _select("f-model", bi("Accelerator", "加速器"), models)
                   + _seg("f-ptype", PRICE, [("ondemand", ON_DEMAND), ("spot", "Spot")])
                   + "</div>")
    kinds = [("", bi("All events", "全部事件")), ("launch", bi("Launches", "上架")),
             ("exit", bi("Exits", "下架"))]
    tl_filters = ('<div class="filters filters--plain" role="group"'
                  + attr("aria-label", "Filters for the timeline", "時間軸的篩選條件") + ">"
                  + _seg("f-kind", bi("Events", "事件"), kinds)
                  + _seg("f-tprov", bi("Cloud", "雲端"), [("", bi("All", "全部")), ("AWS", "AWS"),
                                                          ("Azure", "Azure"), ("GCP", "Google")])
                  + "</div>")
    body = f"""{idx_filters}
<section class="bento"{attr("aria-label", "Price index", "價格指數")}>
  <div class="stats span-12" id="t-kpis" aria-live="polite"></div>
  {panel(bi("Chained price index", "連鎖價格指數"),
         _chart("c-index", ("Chained matched-item price index by cloud, first week = 100",
                            "各雲端的連鎖配對價格指數，第一週 = 100"), "lg"),
         sub=bi("Same SKU, same region, week over week; 100 = each cloud's first collected week.",
                "同一個 SKU、同一個區域，逐週比較；100 = 各雲端收集的第一週。"), span=8, pid="p-index",
         foot=bi("A week's step uses only prices listed in both that week and the one before, so a "
                 "new region or SKU cannot move the line.",
                 "每週的變動只用前後兩週都有列出的價格計算，所以新區域或新 SKU 不會推動這條線。"))}
  {panel(bi("What the index fixes", "指數修正了什麼"),
         _chart("c-naive", ("Naive median price against the chained index for each cloud",
                            "各雲端的單純中位數價格與連鎖指數對照"), "lg"),
         sub=bi("Naive median of whatever is listed (thin) against the chained index (solid).",
                "細線是當週所有上架價格的單純中位數，粗線是連鎖指數。"), span=4, pid="p-naive",
         foot=bi("The median moves whenever the mix of GPUs and regions does, even if no price "
                 "changed.",
                 "只要上架的 GPU 或區域組合變了，中位數就會跟著動，即使沒有任何價格變動。"))}
  {panel(bi("Cheapest machine, week by week", "每週最便宜的機器"), '<div id="c-floors"></div>',
         sub=bi("Cheapest full region per cloud for each machine class of the selected "
                "accelerator, per GPU-hour, host included.",
                "所選加速器的每個機型在各雲端最便宜的正式區域，以每 GPU 小時計價、含主機。"),
         span=12, pid="p-floors")}
  {panel(bi("How often list prices change", "牌價多常變動"),
         _chart("c-changed", ("Share of matched prices that changed each week, by cloud",
                              "各雲端每週有變動的配對價格比例"), "sm"),
         sub='<span id="changed-sub"></span>', span=12, pid="p-changed",
         foot=bi("Share of the prices listed in both a week and the one before that changed "
                 "between them.", "在前後兩週都有列出的價格中，兩週之間有變動的比例。"))}
</section>
<h2 class="section-title">{bi("Launches and exits", "上架與下架")}</h2>
{tl_filters}
<section class="bento"{attr("aria-label", "Launches and exits", "上架與下架")}>
  {panel(bi("Timeline", "時間軸"),
         _chart("c-timeline", ("Launch and exit events by week and cloud", "各雲端每週的上架與下架事件")),
         sub='<span id="tl-sub"></span>', span=7, pid="p-timeline",
         foot=bi("Up triangles are launches, down triangles exits; a bigger mark holds more "
                 "events.", "向上的三角形代表上架，向下代表下架；符號越大，包含的事件越多。"))}
  {panel(bi("Event log", "事件紀錄"),
         '<ol class="events" id="tl-list" tabindex="0"'
         + attr("aria-label", "Launch and exit events, newest first", "上架與下架事件，由新到舊")
         + "></ol>",
         sub=bi("Newest first.", "由新到舊。"), span=5, pid="p-tl-list", table=False,
         foot=bi("A launch is the first week a model, a full region, or a frontier model in a "
                 "region appears after a cloud's first collected week; an exit is the last week "
                 "it was listed before it disappeared. A model the tracker learned to read later "
                 "counts from that week, not as a launch. A price counts once the region has the "
                 "machine, so events follow the lists of machines by region. Google's was not "
                 "rebuilt between 2026-07-15 and 2026-08-10: its events dated 2026-08-10 may be up "
                 "to four weeks older. Azure's has been saved weekly only since 2026-12-21, so "
                 "openings in its regions before that cannot be dated and are left out.",
                 "「上架」是某個型號、某個正式區域，或某區域裡的頂級型號，在該雲端收集首週之後第一次"
                 "出現的那一週；「下架」則是它消失前最後一次列出的那一週。追蹤器較晚才學會辨識的型號，"
                 "從那一週開始計入，不算上架。價格要等該區域確實有這款機器才計入，所以事件以各區域的"
                 "機器清單為準。Google 的清單在 2026-07-15 到 2026-08-10 之間沒有更新，標示為 "
                 "2026-08-10 的事件，實際時間最多可能早四週。Azure 的清單從 2026-12-21 起才每週保存，"
                 "在那之前的區域上架無法判斷是哪一週，因此沒有列出。"))}
</section>"""
    weeks, first, newest = g["weeks"], g["first_week"], g["newest_week"]
    return theme.page(
        slug="trends.html",
        title=("GPU Price Index and Launch Timeline: AWS, Azure and Google Cloud",
               "GPU 價格指數與上架時間軸：AWS、Azure 與 Google Cloud"),
        description=("A chained matched-item price index for GPU list prices at AWS, Azure and "
                     "Google Cloud, the naive median it replaces, and every launch and exit seen "
                     "in the weekly snapshots.",
                     "AWS、Azure 與 Google Cloud GPU 牌價的連鎖配對價格指數、它取代的單純中位數，"
                     "以及每週快照裡看到的每一次上架與下架。"),
        headline=bi("Which way GPU prices are moving", "GPU 價格往哪裡走"),
        lede=bi("List prices almost never change; what changes is where GPUs are sold. A chained "
                "index separates the two, and the timeline shows the launches behind the moves.",
                "牌價幾乎不會變，真正在變的是 GPU 在哪裡賣。連鎖指數把這兩件事分開，時間軸則列出背後的"
                "每一次上架。"),
        meta=bi(f"{weeks} weekly snapshots since {first} · newest week {newest}",
                f"自 {first} 起共 {weeks} 份每週快照 · 最新一週 {newest}"),
        body=body, scripts=("trends.js",))


# --------------------------------------------------------------------------- cloud costs


def _number(iid: str, label: str, value: int, top: int, mode: str = "numeric") -> str:
    return (f'<label class="field"><span class="field__label">{label}</span><input type="number" '
            f'id="{iid}" min="0" max="{top}" step="1" value="{value}" inputmode="{mode}"></label>')


def cloud_page(g: dict) -> str:
    gpu_opts = [("", "No GPUs", "不使用 GPU")] + _class_options(g)
    calc = f"""<div class="filters filters--plain calc" role="group"{attr("aria-label", "Workload", "工作負載")}>
  {_select("w-market", bi("Where", "地點"), [("", "Anywhere: cheapest region", "不限：最便宜的區域")])}
  {_select("w-class", bi("GPU machine", "GPU 機器"), gpu_opts)}
  {_number("w-gpus", bi("GPUs", "GPU 數量"), 8, 4096)}
  {_number("w-gpu-hours", bi("GPU hours", "GPU 時數"), 200, 744)}
  {_number("w-vms", bi("4 vCPU VMs", "4 vCPU VM 數量"), 4, 10000)}
  {_number("w-vm-hours", bi("VM hours", "VM 時數"), 730, 744)}
  {_number("w-storage", bi("Storage TB", "儲存量 TB"), 50, 100000, "decimal")}
  {_number("w-egress", bi("Egress TB", "對外流量 TB"), 10, 100000, "decimal")}
  {_seg("w-ptype", PRICE, [("ondemand", ON_DEMAND), ("spot", "Spot")])}
</div>"""
    gen_filters = ('<div class="filters" role="group"'
                   + attr("aria-label", "Filters for regional prices", "區域價格的篩選條件") + ">"
                   + _seg("g-product", PRICE, [("vm", bi("VM on-demand", "VM 隨需")),
                                               ("vm_spot", bi("VM spot", "VM Spot")),
                                               ("storage", bi("Storage", "儲存")),
                                               ("egress", bi("Egress", "對外流量"))])
                   + _select("g-cont", bi("Continent", "洲別"),
                             [("", "All continents", "全部洲別")] + _continents(g))
                   + f'<label class="field"><span class="field__label">'
                     f'{bi("Egress volume, TB / month", "對外流量，TB/月")}</span>'
                     '<input type="range" id="g-volume" min="0" max="7" step="1" value="3" '
                     'aria-valuetext="5 TB"><span class="field__hint" id="g-volume-out">5 TB</span>'
                     '</label></div>')
    search = ('<div class="field__row"><input type="search" id="g-search"'
              + attr("placeholder", "Filter regions", "篩選區域")
              + attr("aria-label", "Filter regions by name, city or country",
                     "依區域名稱、城市或國家篩選")
              + '></div><div class="fill" id="g-table"></div>')
    body = f"""<h2 class="section-title">{bi("Workload calculator", "工作負載費用試算")}</h2>
<p class="section-lede">{bi("Describe a month of work: hours and egress per month, storage as the amount kept. Each cloud is priced in its cheapest region in the chosen market that sells every part of it.",
                            "描述一個月的工作量：時數與對外流量以每月計，儲存則是保存的資料量。每家雲端都以所選市場中、能提供全部項目的最便宜區域計價。")}</p>
{calc}
<section class="bento"{attr("aria-label", "Monthly cost of the workload", "工作負載的每月費用")}>
  <div class="costs span-12" id="w-costs" aria-live="polite"></div>
  {panel(bi("Cost breakdown", "費用明細"), '<div id="w-breakdown"></div>',
         sub=bi("Monthly list price of each part, in the region chosen for each cloud.",
                "各項目的每月牌價，以各雲端選定的區域計算。"),
         span=7, pid="p-breakdown", table=False)}
  {panel(bi("Monthly total", "每月總額"),
         _chart("c-total", ("Monthly total of the workload at each cloud", "工作負載在各雲端的每月總額"), "sm"),
         sub='<span id="w-total-sub"></span>', span=5, pid="p-total")}
  {panel(bi("Where to run it", "在哪裡跑最划算"), '<div id="w-rank"></div>',
         sub=bi("The same workload in every market, each cloud in its cheapest region there that "
                "sells all of it.", "同一份工作負載放到每個市場，各雲端以當地能提供全部項目的最便宜區域計價。"),
         span=12, pid="p-rank", table=False)}
</section>
<h2 class="section-title">{bi("General prices by region", "各區域的一般價格")}</h2>
{gen_filters}
<section class="bento"{attr("aria-label", "General cloud prices by region", "各區域的一般雲端價格")}>
  {panel(bi("By market", "各市場"),
         _chart("c-general", ("Price of the selected product in each market, one dot per cloud",
                              "所選產品在各市場的價格，每家雲端一個點"), "tall"),
         sub='<span id="g-sub"></span>', span=6, pid="p-general",
         foot=bi("A line joins the cheapest and dearest cloud in each market.",
                 "每個市場裡，最便宜與最貴的雲端之間以線相連。"))}
  {panel(bi("Every region", "所有區域"), search,
         sub=bi("Latest list prices in every full region. Egress is the average per GB at the "
                "volume above.", "每個正式區域的最新牌價。對外流量是上方所選用量下的每 GB 平均價格。"),
         span=6, pid="p-gtable", table=False, cls="panel--fill")}
</section>
<section class="notes"{attr("aria-label", "What the calculator prices", "試算涵蓋的項目")}>
<div class="note"><h2>{bi("What is priced", "計入的項目")}</h2>
<p>{bi("<b>VM:</b> a 4 vCPU / 16 GiB general-purpose machine, Linux: AWS m6i.xlarge, Azure D4s_v5 and Google n2-standard-4, which Google bills as 4 N2 vCPUs and 16 GiB of N2 RAM. <b>Storage:</b> standard object storage (S3 Standard, Azure Hot LRS block blob, Cloud Storage Standard) per GB-month with each provider's volume tiers. <b>Egress:</b> internet data transfer out, with volume tiers. <b>GPU:</b> the like-for-like machine classes from the GPU pages, per GPU-hour with the host included, in the regions that have the machine.",
       "<b>VM：</b>4 vCPU/16 GiB 的通用型機器，Linux：AWS m6i.xlarge、Azure D4s_v5 與 Google n2-standard-4；Google 以 4 個 N2 vCPU 加 16 GiB N2 記憶體計費。<b>儲存：</b>標準物件儲存（S3 Standard、Azure Hot LRS 區塊 Blob、Cloud Storage Standard），以每 GB 每月計價，並套用各家的用量級距。<b>對外流量：</b>傳出到網際網路的資料，套用用量級距。<b>GPU：</b>GPU 頁面的同級機型，以每 GPU 小時計價、含主機，只計入有這款機器的區域。")}</p>
</div>
<div class="note"><h2>{bi("What is not", "未計入的項目")}</h2>
<p>{bi("AWS gives 100 GB of internet egress a month free across the whole account; it is not in the regional price list, so the calculator applies it, as Azure's free 100 GB is in Azure's list. Requests, operations, inter-region transfer, disks, support plans, taxes and every negotiated or committed-use discount are left out. Spot prices move; the calculator uses this week's list.",
       "AWS 每個帳號每月有 100 GB 的免費網際網路對外流量；它不在區域價目表裡，所以由試算器自行扣除（Azure 的 100 GB 免費額度本來就在它的價目表中）。請求數、操作次數、跨區域傳輸、磁碟、支援方案、稅金，以及所有議價或承諾使用折扣都沒有計入。Spot 價格會變動，試算器用的是本週牌價。")}</p>
</div></section>"""
    newest = g["newest_week"]
    return theme.page(
        slug="cloud.html",
        title=("Cloud Cost Calculator by Region: AWS, Azure and Google Cloud",
               "各區域雲端費用試算：AWS、Azure 與 Google Cloud"),
        description=("Price a month of GPU, VM, storage and egress at AWS, Azure and Google Cloud "
                     "in every market, from this week's list prices, with each provider's volume "
                     "tiers.",
                     "依本週牌價與各家用量級距，試算一個月的 GPU、VM、儲存與對外流量在 AWS、Azure 與 "
                     "Google Cloud 各市場的費用。"),
        headline=bi("What a workload costs, cloud by cloud", "同一份工作負載，各家雲端要花多少"),
        lede=bi("GPU hours, general-purpose VMs, object storage and internet egress, priced from "
                "this week's lists in every market with each provider's volume tiers.",
                "GPU 時數、通用型 VM、物件儲存與網際網路對外流量，依本週牌價與各家用量級距，逐一市場"
                "計價。"),
        meta=bi(f"General prices collected weekly since 2026-12-23 · GPU prices week of {newest}",
                f"一般價格自 2026-12-23 起每週收集 · GPU 價格為 {newest} 當週"),
        body=body, scripts=("cloud.js",))


# --------------------------------------------------------------------------- LATEST.md


def _ondemand_per_gpu(df: pd.DataFrame) -> pd.DataFrame:
    out = df[(df["price_type"] == "ondemand") & df["price_usd_per_gpu_hour"].notna()]
    return out[out["price_usd_per_gpu_hour"] > 0]


def latest_md(latest: pd.DataFrame, snapshot_date: str, n_excluded: int = 0,
              class_latest: pd.DataFrame | None = None, n_collected: int | None = None) -> str:
    """`latest` is the week's compared prices, `n_collected` how many were collected."""
    full = regions.primary(regions.annotate(latest))
    d = _ondemand_per_gpu(full)
    order = FLAGSHIP_ORDER + sorted(set(d["gpu_model"]) - set(FLAGSHIP_ORDER))
    floor = (d.groupby(["gpu_model", "provider"])["price_usd_per_gpu_hour"]
              .min().unstack("provider").reindex(order).dropna(how="all"))
    n_regions = len(full[["provider", "region"]].drop_duplicates())
    collected = f"{n_collected:,} price points collected; " if n_collected else ""
    lines = [
        f"# GPU pricing snapshot — week of {snapshot_date}",
        "",
        f"{collected}{len(latest):,} compared across AWS / Azure / GCP, {n_regions} full regions.",
    ]
    reserved = ""
    if class_latest is not None and not class_latest.empty:
        c = class_latest[class_latest["price_type"] == "ondemand"]
        cf = (c.groupby(["class_id", "provider"])["price_per_gpu"].min()
               .unstack("provider").reindex([k.id for k in classes.CLASSES]).dropna(how="all"))
        label = {k.id: k.label for k in classes.CLASSES}
        lines += ["", "Like for like: the cheapest full region on demand for the same class of "
                      "machine, host VM included, **USD per GPU-hour**:", "",
                  "| Machine class | " + " | ".join(cf.columns) + " |",
                  "|---|" + "---|" * len(cf.columns)]
        for cid, row in cf.iterrows():
            cells = [f"${v:,.2f}" if pd.notna(v) else "—" for v in row]
            lines.append(f"| {label[cid]} | " + " | ".join(cells) + " |")
        r = (class_latest[class_latest["price_type"] == "reserved"]
             .groupby("class_id")["price_per_gpu"].min())
        reserved = ", ".join(f"{label[k]} ${r[k]:,.2f}" for k in label if k in r.index)
    lines += [
        "",
        "Google does not sell its H200 and B200 machines on demand, or its A3 High machines with "
        "fewer than eight H100s: they start at Spot, through its Dynamic Workload Scheduler "
        "(capacity you queue for or book for a fixed window) or, for the H200 and B200, against a "
        "reservation" + (f", billed per GPU-hour at {reserved}" if reserved else "") + ". At all "
        "three clouds a price counts only in a region whose list of machines has the machine.",
        "",
        "Every accelerator, from each provider's own SKUs: the cheapest full region on demand, **USD "
        "per GPU-hour** (per chip for AWS's own). Google prices the GPU alone, while AWS and Azure prices include the host VM, so "
        "read this table down a column, not across a row:",
        "",
        "| Accelerator | " + " | ".join(floor.columns) + " |",
        "|---|" + "---|" * len(floor.columns),
    ]
    for model, row in floor.iterrows():
        cells = [f"${v:,.2f}" if pd.notna(v) else "—" for v in row]
        lines.append(f"| {model} | " + " | ".join(cells) + " |")
    if n_excluded:
        lines += ["", f"{n_excluded} price point{'s' if n_excluded != 1 else ''} in this "
                      "snapshot excluded as implausible (under 5% of the week's median for "
                      "that provider, GPU and price type)."]
    lines += ["", "_Auto-generated by the weekly pricing tracker._"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- README.md

_FACT = re.compile(r"(<!-- fact:(\w+) -->)(.*?)(<!-- /fact -->)", re.S)


def readme_facts(g: dict) -> dict[str, str]:
    """The README's live numbers, from the payload the pages render, so the two always agree."""
    full = sum(p["full_regions"] for p in g["providers"].values())
    facts = {
        "history": (f"**{g['history_points']:,} price points across {g['weeks']} weekly "
                    f"snapshots** (weeks of {g['first_week']} to {g['newest_week']})"),
        "week": (f"{g['collected_points']:,} price points, {g['latest_points']:,} of them used in "
                 f"the comparisons, across {full} full regions"),
    }
    cp = pd.DataFrame(g["class_prices"]["rows"], columns=g["class_prices"]["cols"])
    node = (cp[(cp["class_id"] == "8x-h100") & (cp["price_type"] == "ondemand")]
            .groupby("provider")["price_per_gpu"].min().sort_values())
    if len(node):
        name = {"AWS": "AWS", "Azure": "Azure", "GCP": "Google Cloud"}
        parts = [f"${v:,.2f} at {name.get(str(p), str(p))}" for p, v in node.items()]
        parts[0] = parts[0].replace(" at ", " per GPU-hour at ", 1)
        listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        facts["h100"] = f"{listed} (week of {g['newest_week']})"
    return facts


def update_readme(path: Path, facts: dict[str, str]) -> bool:
    """Rewrite the text between each <!-- fact:key --> and <!-- /fact --> pair and nothing else,
    line endings included. Returns whether the file changed."""
    if not path.exists():
        return False
    text = path.read_bytes().decode("utf-8")
    new = _FACT.sub(lambda m: m[1] + facts.get(m[2], m[3]) + m[4], text)
    if new == text:
        return False
    path.write_bytes(new.encode("utf-8"))
    return True


def build(history: pd.DataFrame, everything: pd.DataFrame | None = None) -> None:
    """Write the three pages and their data. `history` is common.consolidate() output; pass its
    `audited` form as `everything` when it is already at hand."""
    general_df = load_general()
    everything = audited(history) if everything is None else everything
    g = export_data.export(history, general_df, everything)

    collected = latest_by_provider(everything)
    clean = compared(everything)
    class_latest = insights.latest_primary(classes.class_prices(clean, general_df))

    theme.write("index.html", gpu_page(g))
    theme.write("trends.html", trends_page(g))
    theme.write("cloud.html", cloud_page(g))
    (DOCS_DIR / "LATEST.md").write_text(
        latest_md(latest_by_provider(clean), clean["week_of"].max(),
                  int((collected["excluded"] == IMPLAUSIBLE).sum()), class_latest,
                  len(collected)),
        encoding="utf-8")
    print(f"summary -> {DOCS_DIR / 'LATEST.md'}")
    if update_readme(REPO_ROOT / "README.md", readme_facts(g)):
        print("live numbers -> README.md")


if __name__ == "__main__":
    from common import consolidate
    build(consolidate())
