from app.rates import FixedRates
from app.service import SplitService

G = "group:test"


def test_chitchat_returns_none(svc):
    assert svc.handle(G, "小明", "哈哈哈") is None


def test_full_trip_flow(svc):
    for name in ["小明", "小華", "阿美"]:
        assert "歡迎" in svc.handle(G, name, "加入")

    assert "#1 午餐 $900" in svc.handle(G, "小明", "記 午餐 900")
    assert "#2" in svc.handle(G, "小華", "記 計程車 300 小明")  # 小華、小明平分
    assert "#3" in svc.handle(G, "阿美", "代墊 飲料 100 小華")  # 阿美幫小華買

    listing = svc.handle(G, "小明", "帳目")
    assert "3 筆" in listing and "合計 $1,300" in listing

    result = svc.handle(G, "小明", "結算")
    # 小明 +900-300-150 = 450；小華 +300-300-150-100 = -250；阿美 +100-300 = -200
    assert "小華 → 小明  $250" in result
    assert "阿美 → 小明  $200" in result
    assert "https://liff.line.me/x?t=" in result


def test_weighted_split(svc):
    reply = svc.handle(G, "小明", "記 燒肉 900 小華*2")
    assert "$300~$600" in reply
    assert "小華 → 小明  $600" in svc.handle(G, "小明", "結算")


def test_foreign_currency_is_converted_and_frozen(svc, store):
    reply = svc.handle(G, "小明", "記 拉麵 ¥1,000 小華")
    assert "¥1,000（≈$200）" in reply
    assert "1 JPY = 0.2000 TWD" in reply
    entry = store.get_entry(G, 1)
    assert entry.currency == "JPY" and entry.amount == 200 and str(entry.original_amount) == "1000"

    # 匯率之後變動，舊帳不受影響
    svc.rates = FixedRates({"JPY": "0.3"})
    assert store.get_entry(G, 1).amount == 200
    assert "小華 → 小明  $100" in svc.handle(G, "小明", "結算")


def test_travel_mode_default_currency(svc, store):
    assert "出國模式" in svc.handle(G, "小明", "幣別 JPY")
    svc.handle(G, "小明", "記 便利商店 500 小華")
    assert store.get_entry(G, 1).currency == "JPY"
    svc.handle(G, "小明", "記 台幣的帳 $500 小華")  # $ 仍是「預設幣別」
    assert store.get_entry(G, 2).currency == "JPY"
    svc.handle(G, "小明", "記 台幣 500 TWD 小華")
    assert store.get_entry(G, 3).currency == "TWD"
    assert "切回" in svc.handle(G, "小明", "幣別 TWD")


def test_unknown_currency_rate(svc):
    assert svc.handle(G, "小明", "記 河粉 50000 VND 小華").startswith("⚠️ 不支援的幣別")


def test_no_members_hint(svc):
    assert "只有你一個人" in svc.handle(G, "小明", "記 午餐 100")


def test_payer_is_someone_else(svc):
    svc.handle(G, "小明", "加入 小明 小華")
    reply = svc.handle(G, "小明", "記 晚餐 1000 付:小華")
    assert "小華 付款" in reply
    assert "小明 → 小華  $500" in svc.handle(G, "小明", "結算")


def test_delete_and_clear(svc):
    svc.handle(G, "小明", "記 午餐 200 小華")
    assert "找不到第 9 筆" in svc.handle(G, "小明", "刪 9")
    assert "已刪除 #1" in svc.handle(G, "小明", "刪 1")
    assert "沒有帳目" in svc.handle(G, "小明", "結算")

    svc.handle(G, "小明", "記 午餐 200 小華")
    assert "無法復原" in svc.handle(G, "小明", "清帳")
    assert "已清空 1 筆" in svc.handle(G, "小明", "清帳 確認")


def test_ledgers_are_isolated(svc):
    svc.handle("group:a", "小明", "記 午餐 200 小華")
    assert "沒有帳目" in svc.handle("group:b", "小明", "帳目")


def test_parse_error_is_friendly(svc):
    assert svc.handle(G, "小明", "記 午餐").startswith("⚠️")


def test_leave(svc):
    svc.handle(G, "小明", "加入 小明 小華")
    assert "已離開" in svc.handle(G, "小明", "退出 小華")
    assert "名單裡沒有" in svc.handle(G, "小明", "退出 小華")


def test_dashboard_link_and_user_remembered(svc, store):
    reply = svc.handle(G, "小明", "儀表板", user_id="U1")
    token = store.ledger(G).share_token
    assert token in reply
    assert store.user_name(G, "U1") == "小明"


def test_dashboard_not_configured(store):
    from tests.conftest import RATES

    plain = SplitService(store, RATES)
    assert "還沒設定" in plain.handle(G, "小明", "圖表")


def test_summary_categories(svc):
    svc.handle(G, "小明", "記 燒肉 600 小華")
    svc.handle(G, "小明", "記 計程車 200 小華")
    s = svc.summary(G)
    assert [(k, v) for k, _, v in s.by_category] == [("food", 600), ("transport", 200)]
    assert s.paid_by == {"小明": 800}
    assert s.consumed_by == {"小明": 400, "小華": 400}
