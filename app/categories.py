"""依項目名稱猜分類，給儀表板的圓餅圖用。簡單關鍵字比對就很夠用。"""

from __future__ import annotations

from typing import Dict, Tuple

CATEGORIES: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "food": ("🍜 餐飲", (
        "餐", "飯", "麵", "鍋", "燒肉", "拉麵", "壽司", "便當", "早午", "宵夜", "小吃", "咖啡", "飲",
        "茶", "酒", "啤酒", "甜點", "蛋糕", "麥當勞", "超商", "全家", "7-11", "711", "零食", "水果", "吃", "便利",
    )),
    "transport": ("🚕 交通", (
        "車", "計程", "uber", "高鐵", "台鐵", "捷運", "公車", "機票", "航空", "油", "停車", "過路",
        "租車", "接送", "jr", "地鐵", "suica", "西瓜卡", "悠遊", "船",
    )),
    "lodging": ("🏨 住宿", ("住", "飯店", "旅館", "民宿", "hotel", "airbnb", "房")),
    "fun": ("🎡 娛樂", (
        "門票", "票", "樂園", "唱歌", "ktv", "電影", "展", "博物館", "溫泉", "按摩", "體驗", "活動",
    )),
    "shopping": ("🛍 購物", ("買", "伴手禮", "禮物", "藥妝", "衣", "超市", "購")),
}  # fmt: skip

OTHER = ("other", "📦 其他")


def categorize(note: str) -> str:
    text = note.lower()
    for key, (_, keywords) in CATEGORIES.items():
        if any(k in text for k in keywords):
            return key
    return OTHER[0]


def label(key: str) -> str:
    return CATEGORIES[key][0] if key in CATEGORIES else OTHER[1]
