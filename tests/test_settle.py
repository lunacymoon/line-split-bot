import random

import pytest

from app.settle import Transfer, balances, settle, split_evenly


def test_split_evenly_exact():
    assert split_evenly(600, ["A", "B", "C"], payer="A") == {"A": 200, "B": 200, "C": 200}


def test_split_remainder_goes_to_payer_first():
    shares = split_evenly(100, ["A", "B", "C"], payer="B")
    assert shares == {"A": 33, "B": 34, "C": 33}
    assert sum(shares.values()) == 100


def test_split_remainder_when_payer_not_participating():
    shares = split_evenly(101, ["B", "C"], payer="A")
    assert shares == {"B": 51, "C": 50}


def test_split_rejects_bad_input():
    with pytest.raises(ValueError):
        split_evenly(0, ["A"], "A")
    with pytest.raises(ValueError):
        split_evenly(100, [], "A")


def test_balances_and_settle_simple():
    entries = [
        ("A", 900, {"A": 300, "B": 300, "C": 300}),
        ("B", 300, {"A": 100, "B": 100, "C": 100}),
    ]
    net = balances(entries)
    assert net == {"A": 500, "B": -100, "C": -400}
    assert settle(net) == [Transfer("C", "A", 400), Transfer("B", "A", 100)]


def test_settle_everyone_even():
    assert settle({"A": 0, "B": 0}) == []


def test_settle_rejects_unbalanced():
    with pytest.raises(ValueError):
        settle({"A": 10, "B": -5})


@pytest.mark.parametrize("seed", range(30))
def test_settle_random_ledgers_clear_all_debts(seed):
    rng = random.Random(seed)
    people = [f"P{i}" for i in range(rng.randint(2, 8))]
    entries = []
    for _ in range(rng.randint(1, 15)):
        payer = rng.choice(people)
        group = rng.sample(people, rng.randint(1, len(people)))
        amount = rng.randint(1, 5000)
        entries.append((payer, amount, split_evenly(amount, group, payer)))

    net = balances(entries)
    transfers = settle(net)

    after = dict(net)
    for t in transfers:
        assert t.amount > 0
        after[t.debtor] += t.amount
        after[t.creditor] -= t.amount
    assert all(v == 0 for v in after.values())
    assert len(transfers) <= max(len(people) - 1, 0)


def test_split_weighted():
    from app.settle import split_weighted

    assert split_weighted(900, {"A": 2, "B": 1}, payer="A") == {"A": 600, "B": 300}
    shares = split_weighted(1000, {"A": 1, "B": 2, "C": 3}, payer="C")
    assert sum(shares.values()) == 1000
    assert shares == {"A": 166, "B": 333, "C": 501}
