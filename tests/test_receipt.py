from decimal import Decimal

import pytest

from app.receipt import ReceiptResult, parse_result


def test_valid_receipt():
    r = parse_result({"is_receipt": True, "merchant": " 全家 ", "total": 135, "currency": "twd"})
    assert r == ReceiptResult("全家", Decimal("135"), "TWD")
    assert r.command() == "記 全家 135 TWD"


def test_decimal_total_command():
    assert ReceiptResult("Cafe", Decimal("12.50"), "USD").command() == "記 Cafe 12.5 USD"


@pytest.mark.parametrize(
    "data",
    [
        {"is_receipt": False, "merchant": "", "total": 0, "currency": ""},
        {"is_receipt": True, "merchant": "x", "total": 0, "currency": "TWD"},
        {"is_receipt": True, "merchant": "x", "total": 10, "currency": "???"},
        {"is_receipt": True, "merchant": "x", "total": "abc", "currency": "TWD"},
    ],
)
def test_rejects_bad_output(data):
    assert parse_result(data) is None
