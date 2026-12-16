"""把指令套用到帳本、產生回覆文字，也提供儀表板 API 用的結構化資料。與 LINE SDK 無關。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, Dict, List, Optional, Tuple

from app import parser
from app.categories import categorize, label
from app.parser import (
    AddExpense,
    Clear,
    Dashboard,
    DeleteEntry,
    Help,
    Join,
    Leave,
    ListEntries,
    Money,
    ParseError,
    SetCurrency,
    Settle,
)
from app.rates import RateError, RateProvider, fmt_money
from app.settle import Transfer, balances, settle, split_weighted
from app.store import Entry, LedgerStore

HELP_TEXT = """💸 分帳小幫手 使用說明

👥 加入 ── 把自己加入分帳名單
👥 加入 小明 小華 ── 幫沒在群組的朋友加入
📝 記 午餐 600 ── 我付的，全部成員平分
📝 記 午餐 600 小明 ── 我付的，我跟小明平分
📝 記 晚餐 1200 小明*2 小華 ── 小明吃兩份
📝 記 晚餐 1200 付:小明 ── 小明付的，全部平分
🤝 代墊 計程車 300 小明 ── 幫小明付，我不分攤
🌏 記 拉麵 ¥1200 ── 外幣自動換算台幣
✈️ 幣別 JPY ── 出國模式：沒寫幣別都當日圓
📋 帳目 ── 看所有帳目
🗑 刪 3 ── 刪除第 3 筆
🧮 結算 ── 算出誰該付誰
📊 儀表板 ── 打開圖表與明細
🧹 清帳 確認 ── 結清後清空帳目
📷 傳收據照片 ── 自動辨識金額（若有開啟）"""

MAX_BASE_AMOUNT = 10_000_000


class ServiceError(ValueError):
    """操作失敗，訊息可直接回覆給使用者。"""


@dataclass
class Summary:
    base_currency: str
    default_currency: str
    members: List[str]
    entries: List[Entry]
    net: Dict[str, int]
    transfers: List[Transfer]
    total: int
    by_category: List[Tuple[str, str, int]] = field(default_factory=list)  # (key, label, amount)
    paid_by: Dict[str, int] = field(default_factory=dict)
    consumed_by: Dict[str, int] = field(default_factory=dict)


class SplitService:
    def __init__(
        self,
        store: LedgerStore,
        rates: RateProvider,
        base_currency: str = "TWD",
        dashboard_url: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.store = store
        self.rates = rates
        self.base = base_currency
        self.dashboard_url = dashboard_url

    def fmt(self, n: int) -> str:
        return fmt_money(Decimal(n), self.base)

    # ------------------------------------------------------------------
    def handle(self, ledger_id: str, sender: str, text: str, user_id: str = "") -> Optional[str]:
        """處理一則訊息。不是指令回傳 None（bot 不回話）。"""
        try:
            cmd = parser.parse(text)
        except ParseError as exc:
            return f"⚠️ {exc}"
        if cmd is None:
            return None
        self.store.remember_user(ledger_id, user_id, sender)

        try:
            if isinstance(cmd, Help):
                return HELP_TEXT
            if isinstance(cmd, Join):
                return self._join(ledger_id, cmd.names or [sender])
            if isinstance(cmd, Leave):
                return self._leave(ledger_id, cmd.name)
            if isinstance(cmd, AddExpense):
                return self._describe(self.add_expense(ledger_id, sender, cmd))
            if isinstance(cmd, SetCurrency):
                return self._set_currency(ledger_id, cmd.currency)
            if isinstance(cmd, ListEntries):
                return self._list(ledger_id)
            if isinstance(cmd, DeleteEntry):
                return self._delete(ledger_id, cmd.seq)
            if isinstance(cmd, Settle):
                return self._settle(ledger_id)
            if isinstance(cmd, Dashboard):
                return self._dashboard(ledger_id)
            if isinstance(cmd, Clear):
                return self._clear(ledger_id, cmd.confirmed)
        except (ServiceError, RateError) as exc:
            return f"⚠️ {exc}"
        return None  # pragma: no cover

    # ---- 給 LINE 與網頁共用的操作 ----------------------------------------
    def add_expense(self, ledger_id: str, sender: str, cmd: AddExpense) -> Entry:
        ledger = self.store.ledger(ledger_id)
        payer = cmd.payer or sender

        if cmd.participants:
            weights = dict(cmd.participants)
            if not cmd.payer_excluded and payer not in weights:
                weights = {payer: 1, **weights}
        else:
            people = self.store.members(ledger_id)
            if payer not in people:
                people.insert(0, payer)
            if len(people) < 2:
                raise ServiceError("🤔 名單上只有你一個人。\n請大家先輸入「加入」，或直接寫要跟誰分：記 午餐 600 小明")
            weights = {p: 1 for p in people}
        if cmd.payer_excluded:
            weights.pop(payer, None)
        if not weights:
            raise ServiceError("至少要有一位分攤者")

        currency = cmd.money.currency or ledger.default_currency
        rate = self.rates.rate(currency, self.base)
        amount = int((cmd.money.amount * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        if amount <= 0:
            raise ServiceError("換算後金額太小了")
        if amount > MAX_BASE_AMOUNT:
            raise ServiceError(f"金額太大了（上限 {self.fmt(MAX_BASE_AMOUNT)}），確定嗎？")

        shares = split_weighted(amount, weights, payer)
        self.store.add_members(ledger_id, [payer, *shares])
        seq = self.store.add_entry(
            ledger_id,
            payer,
            amount,
            cmd.note,
            shares,
            created_by=sender,
            currency=currency,
            original_amount=cmd.money.amount if currency != self.base else None,
            rate=rate,
            category=categorize(cmd.note),
        )
        entry = self.store.get_entry(ledger_id, seq)
        assert entry is not None
        return entry

    def delete_entry(self, ledger_id: str, seq: int) -> Entry:
        entry = self.store.delete_entry(ledger_id, seq)
        if entry is None:
            raise ServiceError(f"找不到第 {seq} 筆，輸入「帳目」看看編號")
        return entry

    def summary(self, ledger_id: str) -> Summary:
        ledger = self.store.ledger(ledger_id)
        entries = self.store.entries(ledger_id)
        net = balances((e.payer, e.amount, e.shares) for e in entries)
        members = self.store.members(ledger_id)
        for m in members:
            net.setdefault(m, 0)

        cats: Dict[str, int] = defaultdict(int)
        paid: Dict[str, int] = defaultdict(int)
        consumed: Dict[str, int] = defaultdict(int)
        for e in entries:
            cats[e.category] += e.amount
            paid[e.payer] += e.amount
            for name, share in e.shares.items():
                consumed[name] += share

        return Summary(
            base_currency=self.base,
            default_currency=ledger.default_currency,
            members=members,
            entries=entries,
            net=net,
            transfers=settle(net),
            total=sum(e.amount for e in entries),
            by_category=sorted(((k, label(k), v) for k, v in cats.items()), key=lambda x: -x[2]),
            paid_by=dict(paid),
            consumed_by=dict(consumed),
        )

    # ---- 文字回覆 --------------------------------------------------------
    def _money_text(self, e: Entry) -> str:
        if e.original_amount is None or e.currency == self.base:
            return self.fmt(e.amount)
        return f"{fmt_money(e.original_amount, e.currency)}（≈{self.fmt(e.amount)}）"

    def _describe(self, e: Entry) -> str:
        per = sorted(set(e.shares.values()))
        each = self.fmt(per[0]) if len(per) == 1 else f"{self.fmt(per[0])}~{self.fmt(per[-1])}"
        rate_line = ""
        if e.original_amount is not None and e.currency != self.base:
            rate_line = f"\n💱 1 {e.currency} = {e.rate:.4f} {self.base}"
        return (
            f"✅ #{e.seq} {e.note} {self._money_text(e)}\n"
            f"💳 {e.payer} 付款\n"
            f"👥 {'、'.join(e.shares)}（{len(e.shares)} 人，每人 {each}）" + rate_line
        )

    def _join(self, ledger_id: str, names: List[str]) -> str:
        added = self.store.add_members(ledger_id, names)
        members = self.store.members(ledger_id)
        head = f"👋 歡迎 {'、'.join(added)}！" if added else "都已經在名單裡囉"
        return f"{head}\n目前成員（{len(members)}）：{'、'.join(members)}"

    def _leave(self, ledger_id: str, name: str) -> str:
        if not self.store.remove_member(ledger_id, name):
            return f"名單裡沒有「{name}」"
        return f"👋 {name} 已離開分帳名單（之前的帳目仍保留）"

    def _set_currency(self, ledger_id: str, currency: str) -> str:
        self.rates.rate(currency, self.base)  # 先確認拿得到匯率
        self.store.set_default_currency(ledger_id, currency)
        if currency == self.base:
            return f"🏠 已切回 {currency}，沒寫幣別的帳都當 {currency}"
        return f"✈️ 出國模式：之後沒寫幣別的帳都當 {currency}，結算時自動換成 {self.base}\n切回來：幣別 {self.base}"

    def _list(self, ledger_id: str) -> str:
        entries = self.store.entries(ledger_id)
        if not entries:
            return "📭 目前沒有帳目，輸入「記 午餐 600」開始記帳"
        lines = [f"📋 帳目（{len(entries)} 筆）"]
        lines += [self._entry_line(e) for e in entries]
        lines.append(f"合計 {self.fmt(sum(e.amount for e in entries))}")
        return "\n".join(lines)

    def _entry_line(self, e: Entry) -> str:
        return f"#{e.seq} {e.note} {self._money_text(e)}｜{e.payer} 付｜{'、'.join(e.shares)}"

    def _delete(self, ledger_id: str, seq: int) -> str:
        return f"🗑 已刪除 {self._entry_line(self.delete_entry(ledger_id, seq))}"

    def _settle(self, ledger_id: str) -> str:
        s = self.summary(ledger_id)
        if not s.entries:
            return "📭 目前沒有帳目，不用結算 🎉"
        lines = [f"🧮 結算（{len(s.entries)} 筆，共 {self.fmt(s.total)}）", ""]
        if not s.transfers:
            lines.append("大家剛好打平，不用轉帳 🎉")
        else:
            lines += [f"💸 {t.debtor} → {t.creditor}  {self.fmt(t.amount)}" for t in s.transfers]
        lines += ["", "📊 個人收支"]
        for name, value in sorted(s.net.items(), key=lambda kv: -kv[1]):
            sign = "+" if value > 0 else ("-" if value < 0 else "±")
            lines.append(f"{name} {sign}{self.fmt(abs(value))}")
        if self.dashboard_url:
            lines += ["", f"📈 圖表與明細：{self.dashboard_url(self.store.ledger(ledger_id).share_token)}"]
        lines += ["", "轉完帳後輸入「清帳 確認」重新開始"]
        return "\n".join(lines)

    def _dashboard(self, ledger_id: str) -> str:
        if not self.dashboard_url:
            return "📊 儀表板還沒設定（需要 LIFF_ID），先用「帳目」和「結算」吧"
        url = self.dashboard_url(self.store.ledger(ledger_id).share_token)
        return f"📊 分帳儀表板\n{url}\n（只有這個群組裡用過 bot 的人能打開）"

    def _clear(self, ledger_id: str, confirmed: bool) -> str:
        if not confirmed:
            return "⚠️ 這會刪掉所有帳目且無法復原。\n確定的話請輸入「清帳 確認」"
        n = self.store.clear(ledger_id)
        return f"🧹 已清空 {n} 筆帳目，成員名單保留"


def expense_command(
    note: str,
    amount: Decimal,
    currency: Optional[str] = None,
    participants: Optional[List[Tuple[str, int]]] = None,
    payer: Optional[str] = None,
    payer_excluded: bool = False,
) -> AddExpense:
    """網頁表單用：不經文字解析直接建立記帳指令。"""
    if amount <= 0:
        raise ServiceError("金額要大於 0")
    return AddExpense(
        note=note.strip() or "未命名",
        money=Money(amount, currency),
        participants=participants or [],
        payer=payer,
        payer_excluded=payer_excluded,
    )
