import sqlite3

from app.store import MIGRATIONS, LedgerStore


def test_migrates_v1_database(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(MIGRATIONS[0])
    conn.execute(
        "INSERT INTO entries (ledger_id, seq, payer, amount, note, created_by) VALUES ('g', 1, 'A', 100, '舊帳', 'A')"
    )
    conn.execute("INSERT INTO shares (entry_id, name, amount) VALUES (1, 'A', 50), (1, 'B', 50)")
    conn.commit()
    conn.close()

    store = LedgerStore(str(path))
    assert store.schema_version == len(MIGRATIONS)
    (entry,) = store.entries("g")
    assert entry.note == "舊帳" and entry.currency == "TWD" and entry.shares == {"A": 50, "B": 50}
    store.close()

    # 重開不會重跑遷移
    assert LedgerStore(str(path)).schema_version == len(MIGRATIONS)


def test_share_tokens_are_unique_and_stable(store):
    a, b = store.ledger("g1"), store.ledger("g2")
    assert a.share_token != b.share_token
    assert store.ledger("g1").share_token == a.share_token
    assert store.ledger_by_token(a.share_token).ledger_id == "g1"
    assert store.ledger_by_token("nope") is None
