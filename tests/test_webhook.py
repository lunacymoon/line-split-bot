"""端對端測試：用真的 LINE 簽章打 /callback，Messenger 與收據辨識換成假物件。"""

import base64
import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.auth import StaticVerifier
from app.config import Settings
from app.main import create_app
from app.receipt import ReceiptResult
from app.store import LedgerStore
from tests.conftest import RATES

SECRET = "test-secret"


class FakeMessenger:
    def __init__(self):
        self.replies = []
        self.lookups = 0

    async def display_name(self, source):
        self.lookups += 1
        return {"U1": "小明", "U2": "小華"}[source.user_id]

    async def reply(self, reply_token, text, quick_replies=None):
        self.replies.append((text, quick_replies))

    async def image(self, message_id):
        return b"fake-jpeg"


class FakeReader:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    async def read(self, image, media_type):
        self.calls += 1
        return self.result


def _event(user, message, token="r"):
    return {
        "type": "message",
        "mode": "active",
        "timestamp": 0,
        "webhookEventId": "x",
        "deliveryContext": {"isRedelivery": False},
        "replyToken": token,
        "source": {"type": "group", "groupId": "G1", "userId": user},
        "message": message,
    }


def text(user, t):
    return _event(user, {"type": "text", "id": "1", "quoteToken": "q", "text": t})


def image(user):
    return _event(user, {"type": "image", "id": "2", "quoteToken": "q", "contentProvider": {"type": "line"}})


def _post(client, events):
    body = json.dumps({"destination": "D", "events": events})
    sig = base64.b64encode(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest()).decode()
    return client.post("/callback", content=body, headers={"X-Line-Signature": sig})


def make_client(reader=None):
    messenger = FakeMessenger()
    app = create_app(
        Settings(line_channel_secret=SECRET),
        LedgerStore(":memory:"),
        messenger,
        rates=RATES,
        verifier=StaticVerifier(),
        receipt_reader=reader,
    )
    return app, messenger


@pytest.fixture
def ctx():
    app, messenger = make_client()
    with TestClient(app) as client:
        yield client, messenger


def test_health(ctx):
    client, _ = ctx
    assert client.get("/health").json() == {"status": "ok"}


def test_bad_signature_rejected(ctx):
    client, _ = ctx
    r = client.post("/callback", content="{}", headers={"X-Line-Signature": "bad"})
    assert r.status_code == 400


def test_group_conversation(ctx):
    client, messenger = ctx
    r = _post(
        client,
        [
            text("U1", "加入"),
            text("U2", "加入"),
            text("U2", "今天好累喔"),  # 閒聊：不回話、不查名字
            text("U1", "記 火鍋 1,000"),
            text("U2", "結算"),
        ],
    )
    assert r.status_code == 200
    assert messenger.lookups == 4
    assert len(messenger.replies) == 4
    assert "小華 → 小明  $500" in messenger.replies[-1][0]


def test_image_ignored_without_reader(ctx):
    client, messenger = ctx
    _post(client, [image("U1")])
    assert messenger.replies == []


def test_receipt_offers_quick_reply_that_round_trips():
    reader = FakeReader(ReceiptResult(merchant="一蘭 拉麵", total=Decimal("2980"), currency="JPY"))
    app, messenger = make_client(reader)
    with TestClient(app) as client:
        _post(client, [text("U1", "加入"), text("U2", "加入"), image("U1")])
        reply, quick = messenger.replies[-1]
        assert "一蘭 拉麵 ¥2,980" in reply
        assert quick == [("✅ 記這筆", "記 一蘭拉麵 2980 JPY")]

        # 使用者按下按鈕 = 送出那段文字，走一般記帳流程
        _post(client, [text("U1", quick[0][1])])
        assert "¥2,980（≈$596）" in messenger.replies[-1][0]


def test_non_receipt_photo_is_silent():
    reader = FakeReader(None)
    app, messenger = make_client(reader)
    with TestClient(app) as client:
        _post(client, [image("U1")])
    assert reader.calls == 1 and messenger.replies == []


def test_one_bad_event_does_not_break_others(ctx):
    client, messenger = ctx
    r = _post(client, [text("U9", "加入"), text("U1", "加入")])  # U9 查名字會 KeyError
    assert r.status_code == 200
    assert len(messenger.replies) == 1
