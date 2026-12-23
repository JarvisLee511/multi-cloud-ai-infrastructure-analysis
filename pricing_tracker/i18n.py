"""The site's second language: Traditional Chinese as written in Taiwan (zh-Hant-TW).

English is the default and the source. Every visible string has its Chinese twin written beside
it, in the builder or page script that shows it: theme.bi() and theme.tr() in Python, Site.L()
in the browser. This module holds what both sides share, the names the dashboards draw from the
data: continents, countries and markets, and the machine classes.

Usage follows Taiwan, not the mainland: 資料 rather than 數據， 迴歸， 變異數， 信賴區間，
市占率， 澳洲， 義大利， 卡達， 沙烏地阿拉伯. Names of products, companies, cities and cloud
regions stay in English (AWS, Azure, Google Cloud, us-east-1, H100), and so do the terms a
Taiwanese engineer says in English anyway (GPU, VM, SKU, Spot). tests/test_i18n.py holds the
words and characters that would give a mainland or machine translation away.
"""
from __future__ import annotations

ZH = "zh-Hant-TW"

CONTINENTS = {
    "Africa": "非洲", "Asia": "亞洲", "Europe": "歐洲", "Middle East": "中東",
    "North America": "北美洲", "Oceania": "大洋洲", "South America": "南美洲",
}

# Markets are countries, except that the United States is split in three (regions.py).
MARKETS = {"US East": "美國東部", "US Central": "美國中部", "US West": "美國西部"}

# Every country in region_geo.csv and in the Stack Overflow survey extract, under both of
# the names they arrive with.
COUNTRIES = {
    "Argentina": "阿根廷", "Australia": "澳洲", "Austria": "奧地利", "Bahrain": "巴林",
    "Bangladesh": "孟加拉", "Belgium": "比利時", "Brazil": "巴西", "Bulgaria": "保加利亞",
    "Canada": "加拿大", "Chile": "智利", "China": "中國", "Colombia": "哥倫比亞",
    "Croatia": "克羅埃西亞", "Czech Republic": "捷克", "Denmark": "丹麥", "Egypt": "埃及",
    "Estonia": "愛沙尼亞", "Finland": "芬蘭", "France": "法國", "Georgia": "喬治亞",
    "Germany": "德國", "Greece": "希臘", "Hong Kong": "香港", "Hong Kong (S.A.R.)": "香港",
    "Hungary": "匈牙利", "India": "印度", "Indonesia": "印尼",
    "Iran, Islamic Republic of...": "伊朗", "Ireland": "愛爾蘭", "Israel": "以色列",
    "Italy": "義大利", "Japan": "日本", "Jordan": "約旦", "Kenya": "肯亞", "Kuwait": "科威特",
    "Latvia": "拉脫維亞", "Lithuania": "立陶宛", "Luxembourg": "盧森堡", "Malaysia": "馬來西亞",
    "Mexico": "墨西哥", "Morocco": "摩洛哥", "Nepal": "尼泊爾", "Netherlands": "荷蘭",
    "New Zealand": "紐西蘭", "Nigeria": "奈及利亞", "Norway": "挪威", "Oman": "阿曼",
    "Pakistan": "巴基斯坦", "Peru": "秘魯", "Philippines": "菲律賓", "Poland": "波蘭",
    "Portugal": "葡萄牙", "Qatar": "卡達", "Romania": "羅馬尼亞", "Russian Federation": "俄羅斯",
    "Saudi Arabia": "沙烏地阿拉伯", "Serbia": "塞爾維亞", "Singapore": "新加坡",
    "Slovakia": "斯洛伐克", "Slovenia": "斯洛維尼亞", "South Africa": "南非",
    "South Korea": "韓國", "Spain": "西班牙", "Sri Lanka": "斯里蘭卡", "Sweden": "瑞典",
    "Switzerland": "瑞士", "Taiwan": "台灣", "Thailand": "泰國", "Turkey": "土耳其",
    "Ukraine": "烏克蘭", "United Arab Emirates": "阿聯", "United Kingdom": "英國",
    "United Kingdom of Great Britain and Northern Ireland": "英國",
    "United States": "美國", "United States of America": "美國", "Uruguay": "烏拉圭",
    "Viet Nam": "越南", "Vietnam": "越南",
}

GEO_ZH = {**CONTINENTS, **MARKETS, **COUNTRIES}

# "8x H100 training node" -> "8x H100 訓練節點": the class labels end in one of these.
_CLASS_SUFFIXES = ((" training node", " 訓練節點"), (" inference VM", " 推論 VM"),
                   (" node", " 節點"))


def geo_zh(name: str) -> str:
    """A continent, country or market in Chinese, or as it came if it has no entry yet."""
    return GEO_ZH.get(name, name)


def class_label_zh(label: str) -> str:
    """A machine class label in Chinese: the model stays, the kind of machine is translated."""
    for en, zh in _CLASS_SUFFIXES:
        if label.endswith(en):
            return label[: -len(en)] + zh
    return label
