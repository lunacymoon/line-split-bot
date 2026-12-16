import pytest

from app.rates import FixedRates
from app.service import SplitService
from app.store import LedgerStore

RATES = FixedRates({"JPY": "0.2", "USD": "32"})


@pytest.fixture
def store():
    s = LedgerStore(":memory:")
    yield s
    s.close()


@pytest.fixture
def svc(store):
    return SplitService(store, RATES, dashboard_url=lambda t: f"https://liff.line.me/x?t={t}")
