"""FastAPI 入口：LINE webhook、儀表板 API 與靜態網頁。"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, List, Optional, Protocol, Tuple

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from linebot.v3 import WebhookParser
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    AsyncApiClient,
    AsyncMessagingApi,
    AsyncMessagingApiBlob,
    Configuration,
    MessageAction,
    QuickReply,
    QuickReplyItem,
    ReplyMessageRequest,
    TextMessage,
)
from linebot.v3.webhooks import (
    GroupSource,
    ImageMessageContent,
    JoinEvent,
    MessageEvent,
    RoomSource,
    TextMessageContent,
)
from starlette.concurrency import run_in_threadpool

from app import api
from app.auth import LineIdTokenVerifier, TokenVerifier
from app.config import Settings
from app.parser import looks_like_command
from app.rates import OpenExchangeRates, RateProvider, fmt_money
from app.receipt import ReceiptReader
from app.service import HELP_TEXT, SplitService
from app.store import LedgerStore

logger = logging.getLogger("line-split-bot")
STATIC_DIR = Path(__file__).parent / "static"

WELCOME = (
    "嗨！我是分帳小幫手 💸\n"
    "大家先輸入「加入」，之後用「記 午餐 600」記帳，最後打「結算」就知道誰該付誰。\n\n" + HELP_TEXT
)

QuickReplies = List[Tuple[str, str]]  # (按鈕文字, 按下去送出的訊息)


class Messenger(Protocol):
    """LINE Messaging API 的最小介面，測試時可替換成假物件。"""

    async def display_name(self, source: object) -> str: ...

    async def reply(self, reply_token: str, text: str, quick_replies: Optional[QuickReplies] = None) -> None: ...

    async def image(self, message_id: str) -> bytes: ...


class LineMessenger:
    def __init__(self, client: AsyncApiClient) -> None:
        self.api = AsyncMessagingApi(client)
        self.blob = AsyncMessagingApiBlob(client)

    async def display_name(self, source: object) -> str:
        user_id = getattr(source, "user_id", None) or ""
        try:
            if isinstance(source, GroupSource):
                profile = await self.api.get_group_member_profile(source.group_id, user_id)
            elif isinstance(source, RoomSource):
                profile = await self.api.get_room_member_profile(source.room_id, user_id)
            else:
                profile = await self.api.get_profile(user_id)
            return str(profile.display_name)
        except Exception:  # 使用者沒加好友等情況拿不到名字
            logger.warning("cannot fetch profile for …%s", user_id[-6:])
            return f"成員{user_id[-4:]}" if user_id else "某人"

    async def reply(self, reply_token: str, text: str, quick_replies: Optional[QuickReplies] = None) -> None:
        qr = None
        if quick_replies:
            qr = QuickReply(
                items=[QuickReplyItem(action=MessageAction(label=lbl[:20], text=t)) for lbl, t in quick_replies]
            )
        await self.api.reply_message(
            ReplyMessageRequest(reply_token=reply_token, messages=[TextMessage(text=text[:5000], quick_reply=qr)])
        )

    async def image(self, message_id: str) -> bytes:
        return bytes(await self.blob.get_message_content(message_id))


def ledger_id_of(source: object) -> str:
    """群組、聊天室、一對一各自一本帳。"""
    if isinstance(source, GroupSource):
        return f"group:{source.group_id}"
    if isinstance(source, RoomSource):
        return f"room:{source.room_id}"
    return f"user:{getattr(source, 'user_id', '')}"


def _default_receipt_reader(settings: Settings) -> Optional[ReceiptReader]:
    if not settings.anthropic_api_key:
        return None
    try:
        from app.receipt import ClaudeReceiptReader

        return ClaudeReceiptReader()
    except ImportError:
        logger.warning("ANTHROPIC_API_KEY 有設定但沒裝 anthropic，請 pip install '.[receipt]'")
        return None


def create_app(
    settings: Optional[Settings] = None,
    store: Optional[LedgerStore] = None,
    messenger: Optional[Messenger] = None,
    rates: Optional[RateProvider] = None,
    verifier: Optional[TokenVerifier] = None,
    receipt_reader: Optional[ReceiptReader] = None,
) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if settings.demo_mode:
        logger.warning("⚠️ DEMO_MODE 開啟：任何人都能用 X-Demo-User 進入儀表板，不要在正式環境使用！")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.store = store or LedgerStore(settings.database_path)
        app.state.service = SplitService(
            app.state.store,
            rates or OpenExchangeRates(),
            base_currency=settings.base_currency,
            dashboard_url=settings.dashboard_url if settings.liff_id else None,
        )
        app.state.verifier = verifier or LineIdTokenVerifier(settings.line_login_channel_id)
        app.state.receipt_reader = receipt_reader if receipt_reader is not None else _default_receipt_reader(settings)
        api_client = None
        if messenger is not None:
            app.state.messenger = messenger
        else:
            api_client = AsyncApiClient(Configuration(access_token=settings.line_channel_access_token))
            app.state.messenger = LineMessenger(api_client)
        if settings.demo_mode:
            from app.demo import seed_demo

            seed_demo(app.state.store)
        yield
        if api_client is not None:
            await api_client.close()
        if store is None:
            app.state.store.close()

    app = FastAPI(title="LINE 分帳小幫手", version="3.0.0", lifespan=lifespan)
    app.include_router(api.router)
    app.mount("/liff", StaticFiles(directory=STATIC_DIR, html=True), name="liff")
    webhook_parser = WebhookParser(settings.line_channel_secret)

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/liff/?t=demo" if settings.demo_mode else "/docs")

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.post("/callback")
    async def callback(request: Request, x_line_signature: str = Header(...)) -> str:
        body = (await request.body()).decode()
        try:
            events = webhook_parser.parse(body, x_line_signature)
        except InvalidSignatureError:
            raise HTTPException(status_code=400, detail="Invalid signature") from None

        for event in events:
            try:
                await _handle_event(request.app, event)
            except Exception:  # 一個事件失敗不要影響其他事件，也不要讓 LINE 重送
                logger.exception("failed to handle %s", type(event).__name__)
        return "OK"

    return app


async def _handle_event(app: FastAPI, event: object) -> None:
    messenger: Messenger = app.state.messenger
    service: SplitService = app.state.service

    if isinstance(event, JoinEvent):
        await messenger.reply(event.reply_token, WELCOME)
        return
    if not isinstance(event, MessageEvent):
        return

    source = event.source
    ledger_id = ledger_id_of(source)
    user_id = getattr(source, "user_id", None) or ""

    if isinstance(event.message, TextMessageContent):
        text = event.message.text
        if not looks_like_command(text):
            return  # 一般聊天，保持安靜
        sender = await messenger.display_name(source)
        reply = await run_in_threadpool(service.handle, ledger_id, sender, text, user_id)
        if reply:
            await messenger.reply(event.reply_token, reply)

    elif isinstance(event.message, ImageMessageContent):
        reader: Optional[ReceiptReader] = app.state.receipt_reader
        in_group = isinstance(source, (GroupSource, RoomSource))
        if reader is None or (in_group and not app.state.settings.receipt_in_groups):
            return
        image = await messenger.image(event.message.id)
        result = await reader.read(image, "image/jpeg")
        if result is None:
            return  # 不是收據就安靜
        command = result.command()
        await messenger.reply(
            event.reply_token,
            f"🧾 辨識到 {result.merchant} {fmt_money(result.total, result.currency)}\n"
            f"點下面按鈕就會記成大家平分；要改分攤方式可以自己輸入：\n{command} 小明 小華",
            quick_replies=[("✅ 記這筆", command)],
        )


app = create_app()
