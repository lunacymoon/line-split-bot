"""匯率：記帳當下把外幣換算成結算幣別，匯率會跟著帳目存下來，之後不會變動。"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from decimal import Decimal
from typing import Dict, Mapping, Optional, Protocol, Tuple

logger = logging.getLogger(__name__)

# 常見寫法 → ISO 4217
CURRENCY_ALIASES: Dict[str, str] = {
    "NT$": "TWD", "NT": "TWD", "NTD": "TWD", "TWD": "TWD", "台幣": "TWD",
    "¥": "JPY", "￥": "JPY", "JPY": "JPY", "日圓": "JPY", "日幣": "JPY", "円": "JPY",
    "US$": "USD", "USD": "USD", "美金": "USD", "美元": "USD",
    "₩": "KRW", "KRW": "KRW", "韓元": "KRW", "韓幣": "KRW",
    "€": "EUR", "EUR": "EUR", "歐元": "EUR",
    "HK$": "HKD", "HKD": "HKD", "港幣": "HKD",
    "£": "GBP", "GBP": "GBP", "英鎊": "GBP",
    "THB": "THB", "泰銖": "THB", "฿": "THB",
    "SGD": "SGD", "S$": "SGD", "新幣": "SGD",
    "CNY": "CNY", "RMB": "CNY", "人民幣": "CNY",
    "AUD": "AUD", "A$": "AUD", "澳幣": "AUD",
    "VND": "VND", "越南盾": "VND",
}  # fmt: skip

# 沒有小數位的幣別（顯示用）
ZERO_DECIMAL = {"TWD", "JPY", "KRW", "VND"}


class RateError(RuntimeError):
    """拿不到匯率，訊息可直接回覆給使用者。"""


class RateProvider(Protocol):
    def rate(self, from_currency: str, to_currency: str) -> Decimal: ...


class FixedRates:
    """測試與離線用：給定 1 單位外幣 = 多少結算幣別。"""

    def __init__(self, to_base: Mapping[str, str], base: str = "TWD") -> None:
        self.base = base
        self.to_base = {k: Decimal(v) for k, v in to_base.items()}
        self.to_base[base] = Decimal(1)

    def rate(self, from_currency: str, to_currency: str) -> Decimal:
        try:
            return self.to_base[from_currency] / self.to_base[to_currency]
        except KeyError as exc:
            raise RateError(f"不支援的幣別 {exc.args[0]}") from None


class OpenExchangeRates:
    """使用 open.er-api.com 免金鑰的每日匯率，記憶體快取 6 小時。"""

    URL = "https://open.er-api.com/v6/latest/{base}"

    def __init__(self, ttl_seconds: int = 6 * 3600, timeout: float = 5.0) -> None:
        self.ttl = ttl_seconds
        self.timeout = timeout
        self._cache: Dict[str, Tuple[float, Dict[str, Decimal]]] = {}
        self._lock = threading.Lock()

    def _table(self, base: str) -> Dict[str, Decimal]:
        with self._lock:
            cached = self._cache.get(base)
            if cached and time.time() - cached[0] < self.ttl:
                return cached[1]
        try:
            with urllib.request.urlopen(self.URL.format(base=base), timeout=self.timeout) as resp:  # noqa: S310
                data = json.load(resp)
        except Exception as exc:
            logger.warning("rate fetch failed: %s", exc)
            if cached:  # 網路掛了就先用舊的
                return cached[1]
            raise RateError("暫時拿不到匯率，請稍後再試") from None
        if data.get("result") != "success":
            raise RateError("匯率服務回應異常，請稍後再試")
        table = {k: Decimal(str(v)) for k, v in data["rates"].items()}
        with self._lock:
            self._cache[base] = (time.time(), table)
        return table

    def rate(self, from_currency: str, to_currency: str) -> Decimal:
        if from_currency == to_currency:
            return Decimal(1)
        table = self._table(to_currency)  # 1 to_currency = table[x] 單位 x
        if from_currency not in table:
            raise RateError(f"不支援的幣別 {from_currency}")
        return Decimal(1) / table[from_currency]


def normalize_currency(token: str) -> Optional[str]:
    token = token.strip()
    return CURRENCY_ALIASES.get(token) or CURRENCY_ALIASES.get(token.upper())


def fmt_money(amount: Decimal, currency: str) -> str:
    text = f"{amount:,.0f}" if currency in ZERO_DECIMAL else f"{amount:,.2f}".rstrip("0").rstrip(".")
    symbol = {"TWD": "$", "JPY": "¥", "USD": "US$", "KRW": "₩", "EUR": "€", "GBP": "£"}.get(currency)
    return f"{symbol}{text}" if symbol else f"{text} {currency}"
