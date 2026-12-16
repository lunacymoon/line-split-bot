from decimal import Decimal

import pytest

from app.parser import (
    AddExpense,
    Clear,
    Dashboard,
    DeleteEntry,
    Help,
    Join,
    ListEntries,
    Money,
    ParseError,
    SetCurrency,
    Settle,
    looks_like_command,
    parse,
    parse_money,
)


@pytest.mark.parametrize(
    "token,expected",
    [
        ("600", Money(Decimal(600))),
        ("1,200", Money(Decimal(1200))),
        ("$350+250", Money(Decimal(600))),
        ("800元", Money(Decimal(800))),
        ("¥1,200", Money(Decimal(1200), "JPY")),
        ("1200円", Money(Decimal(1200), "JPY")),
        ("12.5USD", Money(Decimal("12.5"), "USD")),
        ("US$9.99", Money(Decimal("9.99"), "USD")),
        ("₩15000", Money(Decimal(15000), "KRW")),
    ],
)
def test_parse_money(token, expected):
    assert parse_money(token) == expected


@pytest.mark.parametrize("token", ["午餐", "7-11", "B1", "2F", "¥12USD"])
def test_not_money(token):
    assert parse_money(token) is None


def test_chitchat_is_ignored():
    assert parse("今天天氣真好") is None
    assert parse("") is None
    assert not looks_like_command("記得帶傘")
    assert looks_like_command("記 午餐 600")


def test_basic_expense():
    assert parse("記 午餐 600") == AddExpense(note="午餐", money=Money(Decimal(600)))
    assert parse("記 午餐 600 元") == AddExpense(note="午餐", money=Money(Decimal(600)))


def test_expense_with_mentions_weights_and_fullwidth_space():
    cmd = parse("記　麻辣 鍋　1,200 @小明*2 ＠小華 小明")
    assert cmd == AddExpense(note="麻辣 鍋", money=Money(Decimal(1200)), participants=[("小明", 2), ("小華", 1)])


def test_currency_as_separate_token():
    cmd = parse("記 拉麵 1200 JPY 小明")
    assert cmd.money == Money(Decimal(1200), "JPY")
    assert cmd.participants == [("小明", 1)]


def test_expense_with_payer():
    cmd = parse("記 晚餐 900 付：小明")
    assert cmd == AddExpense(note="晚餐", money=Money(Decimal(900)), payer="小明")


def test_advance_payment_requires_people():
    assert parse("代墊 計程車 300 小明") == AddExpense(
        note="計程車", money=Money(Decimal(300)), participants=[("小明", 1)], payer_excluded=True
    )
    with pytest.raises(ParseError):
        parse("代墊 計程車 300")


@pytest.mark.parametrize("text", ["記 午餐", "記 午餐 0", "記 豪宅 999999999", "幣別", "幣別 火星幣"])
def test_errors(text):
    with pytest.raises(ParseError):
        parse(text)


def test_other_commands():
    assert parse("加入") == Join(names=[])
    assert parse("加入 @小明 小華") == Join(names=["小明", "小華"])
    assert parse("幣別 日圓") == SetCurrency("JPY")
    assert parse("帳目") == ListEntries()
    assert parse("刪 #3") == DeleteEntry(seq=3)
    assert parse("結算") == Settle()
    assert parse("圖表") == Dashboard()
    assert parse("清帳") == Clear(confirmed=False)
    assert parse("清帳 確認") == Clear(confirmed=True)
    assert parse("help") == Help()
    with pytest.raises(ParseError):
        parse("刪 abc")
