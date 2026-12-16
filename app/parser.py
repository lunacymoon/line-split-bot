"""把聊天文字解析成指令。純函式，方便測試。

支援的指令（全形/半形空白、冒號皆可）：
    加入 [名字...]               把自己（或朋友）加入分帳名單
    退出 名字                    從名單移除
    記 午餐 600 [小明 小華]      我付的，名單上所有人（或列出的人 + 我）平分
    記 拉麵 ¥1200               外幣，自動換算
    記 晚餐 1200 小明*2 小華     小明分兩份
    記 晚餐 1200 付:小明          小明付的
    代墊 計程車 300 小明          我幫小明付，我自己不分攤
    幣別 JPY                     之後沒寫幣別的帳都當日圓（出國模式）
    帳目 / 明細                  列出所有帳目
    刪 3                         刪除第 3 筆
    結算                         誰該付誰多少
    儀表板 / 圖表                打開網頁儀表板
    清帳 確認                    結清後清空帳目
    說明 / help
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import List, Optional, Tuple, Union

from app.rates import normalize_currency

_SPACES = re.compile(r"[\s　]+")
_NUM = r"\d[\d,]*(?:\.\d+)?"
_AMOUNT = re.compile(rf"^(?P<pre>[^\d\s]*?)(?P<num>{_NUM}(?:\s*[+＋]\s*{_NUM})*)(?P<post>[^\d\s]*)$")
_PAYER = re.compile(r"^(?:付|付款|付款人)[:：](.+)$")
_WEIGHT = re.compile(r"^(.+?)[*＊×](\d{1,2})$")
_DEFAULT_MARKS = {"", "$", "＄", "元", "塊"}

MAX_AMOUNT = Decimal(100_000_000)


class ParseError(ValueError):
    """使用者輸入格式錯誤，訊息可直接回覆給使用者。"""


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: Optional[str] = None  # None = 帳本預設幣別


@dataclass(frozen=True)
class Join:
    names: List[str] = field(default_factory=list)  # 空 = 自己


@dataclass(frozen=True)
class Leave:
    name: str


@dataclass(frozen=True)
class AddExpense:
    note: str
    money: Money
    participants: List[Tuple[str, int]] = field(default_factory=list)  # (名字, 份數)；空 = 全部成員
    payer: Optional[str] = None  # None = 發話者
    payer_excluded: bool = False  # 代墊：付款人不分攤


@dataclass(frozen=True)
class SetCurrency:
    currency: str


@dataclass(frozen=True)
class ListEntries:
    pass


@dataclass(frozen=True)
class DeleteEntry:
    seq: int


@dataclass(frozen=True)
class Settle:
    pass


@dataclass(frozen=True)
class Dashboard:
    pass


@dataclass(frozen=True)
class Clear:
    confirmed: bool


@dataclass(frozen=True)
class Help:
    pass


Command = Union[Join, Leave, AddExpense, SetCurrency, ListEntries, DeleteEntry, Settle, Dashboard, Clear, Help]

_HELP = ("說明", "help", "幫助", "?", "？")
_EXPENSE = ("記", "記帳", "代墊")
COMMAND_WORDS = frozenset(
    [*_HELP, *_EXPENSE, "加入", "退出", "幣別", "帳目", "明細", "刪", "刪除", "結算", "儀表板", "圖表", "清帳"]
)


def looks_like_command(text: str) -> bool:
    """便宜的預檢：群組裡大部分訊息都是閒聊，不必為它們呼叫 LINE API 查名字。"""
    tokens = _SPACES.split(text.strip(), maxsplit=1)
    return bool(tokens) and tokens[0].lower() in COMMAND_WORDS


def parse_money(token: str) -> Optional[Money]:
    """'600'、'1,200'、'$350+250'、'800元'、'¥1200'、'12.5USD' → Money；不是金額回傳 None。"""
    m = _AMOUNT.match(token.strip())
    if not m:
        return None
    pre, post = m.group("pre"), m.group("post")
    if pre and post:
        return None
    mark = pre or post
    if mark in _DEFAULT_MARKS:
        currency = None
    else:
        currency = normalize_currency(mark)
        if currency is None:
            return None
    try:
        total = sum((Decimal(n.replace(",", "")) for n in re.findall(_NUM, m.group("num"))), Decimal(0))
    except InvalidOperation:
        return None
    return Money(amount=total, currency=currency)


def clean_name(token: str) -> str:
    """去掉 LINE @提及 留下的 @ 與前後標點。"""
    return token.strip().lstrip("@＠").strip("，,、")


def parse(text: str) -> Optional[Command]:
    """解析一則訊息。不是指令就回傳 None（讓 bot 在群組裡保持安靜）。"""
    tokens = [t for t in _SPACES.split(text.strip()) if t]
    if not tokens:
        return None
    head, args = tokens[0].lower(), tokens[1:]

    if head in _HELP:
        return Help()
    if head == "加入":
        return Join(names=[n for n in (clean_name(a) for a in args) if n])
    if head == "退出":
        if len(args) != 1:
            raise ParseError("用法：退出 名字")
        return Leave(name=clean_name(args[0]))
    if head == "幣別":
        currency = normalize_currency(args[0]) if len(args) == 1 else None
        if currency is None:
            raise ParseError("用法：幣別 JPY（支援 TWD、JPY、USD、KRW、EUR、HKD、THB…）")
        return SetCurrency(currency=currency)
    if head in ("帳目", "明細"):
        return ListEntries()
    if head in ("刪", "刪除"):
        if len(args) != 1 or not args[0].lstrip("#").isdigit():
            raise ParseError("用法：刪 編號（例如：刪 3）")
        return DeleteEntry(seq=int(args[0].lstrip("#")))
    if head == "結算":
        return Settle()
    if head in ("儀表板", "圖表"):
        return Dashboard()
    if head == "清帳":
        return Clear(confirmed=bool(args) and args[0] == "確認")
    if head in _EXPENSE:
        return _parse_expense(args, payer_excluded=(head == "代墊"))
    return None


def _parse_expense(args: List[str], payer_excluded: bool) -> AddExpense:
    usage = "用法：記 項目 金額 [分攤的人...]，例如：記 午餐 600 小明 小華"
    if payer_excluded:
        usage = "用法：代墊 項目 金額 分攤的人...，例如：代墊 計程車 300 小明"

    idx = next((i for i, a in enumerate(args) if parse_money(a) is not None), None)
    if idx is None:
        raise ParseError("找不到金額喔！\n" + usage)
    money = parse_money(args[idx])
    assert money is not None
    rest = args[idx + 1 :]

    # 「1200 JPY」：幣別寫成獨立一格
    if rest and rest[0] in _DEFAULT_MARKS:  # 「600 元」
        rest = rest[1:]
    elif rest and money.currency is None:
        trailing = normalize_currency(rest[0])
        if trailing:
            money = Money(money.amount, trailing)
            rest = rest[1:]

    if money.amount <= 0:
        raise ParseError("金額要大於 0")
    if money.amount > MAX_AMOUNT:
        raise ParseError("金額太大了，確定嗎？")

    note = " ".join(args[:idx]) or "未命名"
    payer: Optional[str] = None
    participants: List[Tuple[str, int]] = []
    seen = set()
    for raw in rest:
        m = _PAYER.match(raw)
        if m:
            payer = clean_name(m.group(1))
            continue
        weight = 1
        w = _WEIGHT.match(raw)
        if w:
            raw, weight = w.group(1), int(w.group(2))
            if weight < 1:
                raise ParseError("份數至少要 1")
        name = clean_name(raw)
        if name and name not in seen:
            seen.add(name)
            participants.append((name, weight))

    if payer_excluded and not participants:
        raise ParseError("代墊要寫是幫誰付的\n" + usage)

    return AddExpense(note=note, money=money, participants=participants, payer=payer, payer_excluded=payer_excluded)
