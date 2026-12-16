"""收據拍照辨識（選用）：用 Claude 讀出店名、總金額、幣別，回覆一鍵記帳按鈕。

需要安裝 `pip install '.[receipt]'` 並設定 ANTHROPIC_API_KEY；沒設定時整個功能關閉。
"""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional, Protocol

from app.rates import normalize_currency

logger = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"

PROMPT = """這是一張使用者在 LINE 群組分帳時傳的照片。判斷它是不是收據、發票或帳單。
如果是，讀出：
- merchant：店名，簡短（例如「一蘭拉麵」「全家」），看不出來就用品項類別（例如「晚餐」）
- total：實際要付的總金額（含稅、扣掉折扣後），只要數字
- currency：ISO 4217 幣別代碼，依收據上的符號與語言判斷（台灣發票是 TWD、日本レシート是 JPY）
不是收據的照片（風景、自拍、截圖聊天等）is_receipt 填 false，其他欄位填空字串或 0。"""

SCHEMA = {
    "type": "object",
    "properties": {
        "is_receipt": {"type": "boolean"},
        "merchant": {"type": "string"},
        "total": {"type": "number"},
        "currency": {"type": "string"},
    },
    "required": ["is_receipt", "merchant", "total", "currency"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class ReceiptResult:
    merchant: str
    total: Decimal
    currency: str

    def command(self) -> str:
        """回覆按鈕按下去會送出的文字，交回一般記帳流程處理。"""
        note = self.merchant.replace(" ", "")[:20] or "收據"
        amount = format(self.total.normalize(), "f")
        return f"記 {note} {amount} {self.currency}"


class ReceiptReader(Protocol):
    async def read(self, image: bytes, media_type: str) -> Optional[ReceiptResult]: ...


def parse_result(data: dict) -> Optional[ReceiptResult]:
    """驗證模型輸出；不合理就當作沒辨識到，不要亂記帳。"""
    if not data.get("is_receipt"):
        return None
    try:
        total = Decimal(str(data.get("total", 0)))
    except InvalidOperation:
        return None
    currency = normalize_currency(str(data.get("currency", "")))
    if total <= 0 or currency is None:
        return None
    return ReceiptResult(merchant=str(data.get("merchant", "")).strip() or "收據", total=total, currency=currency)


class ClaudeReceiptReader:
    def __init__(self) -> None:
        import anthropic  # 選用依賴，只有開啟功能才需要

        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic()  # 從環境變數讀 ANTHROPIC_API_KEY

    async def read(self, image: bytes, media_type: str) -> Optional[ReceiptResult]:
        anthropic = self._anthropic
        try:
            response = await self.client.beta.messages.create(
                model=MODEL,
                max_tokens=4096,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": media_type,
                                    "data": base64.standard_b64encode(image).decode(),
                                },
                            },
                            {"type": "text", "text": PROMPT},
                        ],
                    }
                ],
            )
        except anthropic.RateLimitError:
            logger.warning("receipt: rate limited")
            return None
        except anthropic.APIStatusError as exc:
            logger.warning("receipt: api error %s (request %s)", exc.status_code, exc.request_id)
            return None
        except anthropic.APIConnectionError:
            logger.warning("receipt: connection error")
            return None

        if response.stop_reason != "end_turn":
            logger.info("receipt: stop_reason=%s", response.stop_reason)
            return None
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return parse_result(json.loads(text))
        except json.JSONDecodeError:
            return None
