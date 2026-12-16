import pytest
from fastapi.testclient import TestClient

from app.auth import StaticVerifier
from app.config import Settings
from app.main import create_app
from app.service import SplitService
from app.store import LedgerStore
from tests.conftest import RATES

G = "group:G1"


@pytest.fixture
def env():
    store = LedgerStore(":memory:")
    svc = SplitService(store, RATES)
    svc.handle(G, "小明", "加入 小明 小華", user_id="U1")
    svc.handle(G, "小明", "記 燒肉 ¥3,000")
    token = store.ledger(G).share_token
    app = create_app(
        Settings(line_channel_secret="s"),
        store,
        messenger=object(),
        rates=RATES,
        verifier=StaticVerifier({"good": "U1", "stranger": "U9"}),
        receipt_reader=None,
    )
    with TestClient(app) as client:
        yield client, token, store


def auth(t="good"):
    return {"Authorization": f"Bearer {t}"}


def test_requires_login(env):
    client, token, _ = env
    assert client.get(f"/api/ledgers/{token}").status_code == 401
    assert client.get(f"/api/ledgers/{token}", headers=auth("forged")).status_code == 401


def test_non_member_forbidden(env):
    client, token, _ = env
    assert client.get(f"/api/ledgers/{token}", headers=auth("stranger")).status_code == 403


def test_unknown_ledger(env):
    client, _, _ = env
    assert client.get("/api/ledgers/nope", headers=auth()).status_code == 404


def test_demo_header_ignored_outside_demo_mode(env):
    client, token, _ = env
    assert client.get(f"/api/ledgers/{token}", headers={"X-Demo-User": "U1"}).status_code == 401


def test_summary(env):
    client, token, _ = env
    data = client.get(f"/api/ledgers/{token}", headers=auth()).json()
    assert data["me"] == "小明"
    assert data["total"] == 600
    assert data["transfers"] == [{"from": "小華", "to": "小明", "amount": 300}]
    assert data["entries"][0]["original_amount"] == "3000"
    assert data["by_category"][0]["key"] == "food"


def test_add_and_delete_entry(env):
    client, token, store = env
    r = client.post(
        f"/api/ledgers/{token}/entries",
        headers=auth(),
        json={
            "note": "門票",
            "amount": "100",
            "currency": "usd",
            "payer": "小華",
            "participants": [{"name": "小明", "weight": 3}, {"name": "小華"}],
        },
    )
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["amount"] == 3200 and e["shares"] == {"小明": 2400, "小華": 800} and e["created_by"] == "小明"

    assert client.delete(f"/api/ledgers/{token}/entries/{e['seq']}", headers=auth()).status_code == 204
    assert client.delete(f"/api/ledgers/{token}/entries/{e['seq']}", headers=auth()).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"amount": "-1"},
        {"amount": "10", "currency": "XYZ"},
        {"amount": "10", "participants": [{"name": "", "weight": 1}]},
    ],
)
def test_validation(env, body):
    client, token, _ = env
    assert client.post(f"/api/ledgers/{token}/entries", headers=auth(), json=body).status_code == 422


def test_dashboard_page_served(env):
    client, _, _ = env
    r = client.get("/liff/")
    assert r.status_code == 200 and "分帳儀表板" in r.text
