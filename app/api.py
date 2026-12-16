"""儀表板 REST API。權限規則：帶有效的 LINE ID token，且曾在該帳本對 bot 下過指令的人才能存取。"""

from __future__ import annotations

from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.auth import AuthError
from app.rates import RateError, normalize_currency
from app.service import ServiceError, SplitService, Summary, expense_command
from app.store import Entry, Ledger

router = APIRouter(prefix="/api", tags=["dashboard"])


class Viewer(BaseModel):
    ledger_id: str
    share_token: str
    user_id: str
    name: str


async def current_viewer(
    token: str,
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_demo_user: Optional[str] = Header(default=None),
) -> Viewer:
    state = request.app.state
    ledger: Optional[Ledger] = state.store.ledger_by_token(token)
    if ledger is None:
        raise HTTPException(404, "找不到這本帳")

    if state.settings.demo_mode and x_demo_user:
        user_id = x_demo_user
    else:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "請從 LINE 打開儀表板")
        try:
            user_id = await state.verifier.verify(authorization.split(" ", 1)[1])
        except AuthError as exc:
            raise HTTPException(401, str(exc)) from None

    name = state.store.user_name(ledger.ledger_id, user_id)
    if name is None:
        raise HTTPException(403, "你還不是這本帳的成員，先在群組裡對 bot 說「加入」")
    return Viewer(ledger_id=ledger.ledger_id, share_token=ledger.share_token, user_id=user_id, name=name)


def _service(request: Request) -> SplitService:
    return request.app.state.service


# ---- schemas ----------------------------------------------------------------
class EntryOut(BaseModel):
    seq: int
    note: str
    payer: str
    amount: int
    currency: str
    original_amount: Optional[str]
    rate: str
    category: str
    shares: dict
    created_at: str
    created_by: str

    @classmethod
    def of(cls, e: Entry) -> EntryOut:
        return cls(
            seq=e.seq,
            note=e.note,
            payer=e.payer,
            amount=e.amount,
            currency=e.currency,
            original_amount=None if e.original_amount is None else str(e.original_amount),
            rate=str(e.rate),
            category=e.category,
            shares=e.shares,
            created_at=e.created_at,
            created_by=e.created_by,
        )


class SummaryOut(BaseModel):
    me: str
    base_currency: str
    default_currency: str
    members: List[str]
    total: int
    entries: List[EntryOut]
    net: dict
    transfers: List[dict]
    by_category: List[dict]
    paid_by: dict
    consumed_by: dict

    @classmethod
    def of(cls, me: str, s: Summary) -> SummaryOut:
        return cls(
            me=me,
            base_currency=s.base_currency,
            default_currency=s.default_currency,
            members=s.members,
            total=s.total,
            entries=[EntryOut.of(e) for e in reversed(s.entries)],
            net=s.net,
            transfers=[{"from": t.debtor, "to": t.creditor, "amount": t.amount} for t in s.transfers],
            by_category=[{"key": k, "label": lbl, "amount": v} for k, lbl, v in s.by_category],
            paid_by=s.paid_by,
            consumed_by=s.consumed_by,
        )


class Participant(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    weight: int = Field(default=1, ge=1, le=99)


class EntryIn(BaseModel):
    note: str = Field(default="", max_length=60)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: Optional[str] = None
    payer: Optional[str] = Field(default=None, max_length=40)
    participants: List[Participant] = Field(default_factory=list, max_length=50)
    payer_excluded: bool = False


# ---- routes -----------------------------------------------------------------
@router.get("/config")
async def config(request: Request) -> dict:
    s = request.app.state.settings
    return {"liff_id": s.liff_id, "demo": s.demo_mode}


@router.get("/ledgers/{token}", response_model=SummaryOut)
async def get_ledger(viewer: Viewer = Depends(current_viewer), service: SplitService = Depends(_service)):
    summary = await run_in_threadpool(service.summary, viewer.ledger_id)
    return SummaryOut.of(viewer.name, summary)


@router.post("/ledgers/{token}/entries", response_model=EntryOut, status_code=201)
async def add_entry(body: EntryIn, viewer: Viewer = Depends(current_viewer), service: SplitService = Depends(_service)):
    currency = None
    if body.currency:
        currency = normalize_currency(body.currency)
        if currency is None:
            raise HTTPException(422, f"不支援的幣別 {body.currency}")
    try:
        cmd = expense_command(
            note=body.note,
            amount=body.amount,
            currency=currency,
            participants=[(p.name.strip(), p.weight) for p in body.participants],
            payer=body.payer.strip() if body.payer else None,
            payer_excluded=body.payer_excluded,
        )
        entry = await run_in_threadpool(service.add_expense, viewer.ledger_id, viewer.name, cmd)
    except (ServiceError, RateError) as exc:
        raise HTTPException(422, str(exc).lstrip("🤔 ")) from None
    return EntryOut.of(entry)


@router.delete("/ledgers/{token}/entries/{seq}", status_code=204)
async def delete_entry(
    seq: int, viewer: Viewer = Depends(current_viewer), service: SplitService = Depends(_service)
) -> None:
    try:
        await run_in_threadpool(service.delete_entry, viewer.ledger_id, seq)
    except ServiceError as exc:
        raise HTTPException(404, str(exc)) from None
