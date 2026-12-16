"""DEMO_MODE 用的示範帳本：東京五天四夜，打開 /liff/?t=demo 就能看到儀表板。"""

from __future__ import annotations

from app.rates import FixedRates
from app.service import SplitService
from app.store import LedgerStore

DEMO_LEDGER = "demo:tokyo-trip"
DEMO_TOKEN = "demo"
DEMO_USERS = {"demo-xiaoming": "小明", "demo-xiaohua": "小華", "demo-amei": "阿美", "demo-dawei": "大偉"}

SCRIPT = [
    ("小明", "記 機票 32,800 小明 小華 阿美 大偉"),
    ("小華", "幣別 JPY"),
    ("小華", "記 新宿民宿 ¥96,000"),
    ("阿美", "記 一蘭拉麵 ¥4,920"),
    ("大偉", "記 Suica儲值 ¥8,000"),
    ("小明", "記 燒肉 ¥23,400 小明 大偉*2 小華 阿美"),
    ("阿美", "代墊 藥妝 ¥5,280 小華"),
    ("小華", "記 迪士尼門票 ¥37,600"),
    ("大偉", "記 居酒屋 ¥18,700 付:小明"),
    ("小明", "記 伴手禮 ¥6,480 阿美"),
    ("阿美", "記 便利商店 ¥2,150"),
    ("小華", "幣別 TWD"),
    ("小華", "記 機場接送 1,600"),
]


def seed_demo(store: LedgerStore) -> None:
    """建立示範帳本（已存在就略過）。用固定匯率，離線也能跑。"""
    if store.ledger_by_token(DEMO_TOKEN):
        return
    store.create_ledger(DEMO_LEDGER, DEMO_TOKEN)
    service = SplitService(store, FixedRates({"JPY": "0.205"}))
    for user_id, name in DEMO_USERS.items():
        store.remember_user(DEMO_LEDGER, user_id, name)
    store.add_members(DEMO_LEDGER, list(DEMO_USERS.values()))
    for sender, text in SCRIPT:
        reply = service.handle(DEMO_LEDGER, sender, text)
        assert reply and not reply.startswith("⚠️"), (text, reply)
