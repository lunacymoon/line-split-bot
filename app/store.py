"""SQLite 儲存層。每個 LINE 群組 / 聊天室 / 一對一聊天各自一本帳（ledger）。

schema 用 PRAGMA user_version 做版本遷移，舊版資料庫啟動時會自動升級。
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional

MIGRATIONS = [
    # v1：初版
    """
    CREATE TABLE IF NOT EXISTS members (
        ledger_id TEXT NOT NULL,
        name      TEXT NOT NULL,
        PRIMARY KEY (ledger_id, name)
    );
    CREATE TABLE IF NOT EXISTS entries (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        ledger_id  TEXT NOT NULL,
        seq        INTEGER NOT NULL,
        payer      TEXT NOT NULL,
        amount     INTEGER NOT NULL,
        note       TEXT NOT NULL,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        UNIQUE (ledger_id, seq)
    );
    CREATE TABLE IF NOT EXISTS shares (
        entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
        name     TEXT NOT NULL,
        amount   INTEGER NOT NULL,
        PRIMARY KEY (entry_id, name)
    );
    """,
    # v2：多幣別、分類、帳本設定、LINE 使用者對應（儀表板權限）
    """
    ALTER TABLE entries ADD COLUMN currency TEXT NOT NULL DEFAULT 'TWD';
    ALTER TABLE entries ADD COLUMN original_amount TEXT;
    ALTER TABLE entries ADD COLUMN rate TEXT NOT NULL DEFAULT '1';
    ALTER TABLE entries ADD COLUMN category TEXT NOT NULL DEFAULT 'other';
    CREATE TABLE IF NOT EXISTS ledgers (
        ledger_id        TEXT PRIMARY KEY,
        share_token      TEXT NOT NULL UNIQUE,
        default_currency TEXT NOT NULL DEFAULT 'TWD'
    );
    CREATE TABLE IF NOT EXISTS ledger_users (
        ledger_id    TEXT NOT NULL,
        user_id      TEXT NOT NULL,
        display_name TEXT NOT NULL,
        PRIMARY KEY (ledger_id, user_id)
    );
    """,
]


@dataclass(frozen=True)
class Entry:
    seq: int
    payer: str
    amount: int  # 結算幣別（整數）
    note: str
    shares: Dict[str, int]
    currency: str = "TWD"
    original_amount: Optional[Decimal] = None
    rate: Decimal = Decimal(1)
    category: str = "other"
    created_at: str = ""
    created_by: str = ""


@dataclass(frozen=True)
class Ledger:
    ledger_id: str
    share_token: str
    default_currency: str


class LedgerStore:
    def __init__(self, path: str = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.Lock()
        self._migrate()

    def _migrate(self) -> None:
        (version,) = self._conn.execute("PRAGMA user_version").fetchone()
        for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
            with self._conn:
                self._conn.executescript(script)
                self._conn.execute(f"PRAGMA user_version = {i}")

    @property
    def schema_version(self) -> int:
        return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    # ---- ledgers -------------------------------------------------------
    def ledger(self, ledger_id: str) -> Ledger:
        """取得帳本設定，不存在就建立（附一組隨機分享 token 給儀表板連結用）。"""
        row = self._conn.execute(
            "SELECT ledger_id, share_token, default_currency FROM ledgers WHERE ledger_id = ?", (ledger_id,)
        ).fetchone()
        if row:
            return Ledger(*row)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO ledgers (ledger_id, share_token) VALUES (?, ?)",
                (ledger_id, secrets.token_urlsafe(16)),
            )
        return self.ledger(ledger_id)

    def create_ledger(self, ledger_id: str, share_token: str) -> Ledger:
        """指定分享 token 建立帳本（示範資料用）。"""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO ledgers (ledger_id, share_token) VALUES (?, ?)", (ledger_id, share_token)
            )
        return self.ledger(ledger_id)

    def ledger_by_token(self, token: str) -> Optional[Ledger]:
        row = self._conn.execute(
            "SELECT ledger_id, share_token, default_currency FROM ledgers WHERE share_token = ?", (token,)
        ).fetchone()
        return Ledger(*row) if row else None

    def set_default_currency(self, ledger_id: str, currency: str) -> None:
        self.ledger(ledger_id)
        with self._lock, self._conn:
            self._conn.execute("UPDATE ledgers SET default_currency = ? WHERE ledger_id = ?", (currency, ledger_id))

    # ---- LINE users (儀表板權限) ---------------------------------------
    def remember_user(self, ledger_id: str, user_id: str, display_name: str) -> None:
        if not user_id:
            return
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO ledger_users (ledger_id, user_id, display_name) VALUES (?, ?, ?)
                   ON CONFLICT (ledger_id, user_id) DO UPDATE SET display_name = excluded.display_name""",
                (ledger_id, user_id, display_name),
            )

    def user_name(self, ledger_id: str, user_id: str) -> Optional[str]:
        row = self._conn.execute(
            "SELECT display_name FROM ledger_users WHERE ledger_id = ? AND user_id = ?", (ledger_id, user_id)
        ).fetchone()
        return row[0] if row else None

    # ---- members -------------------------------------------------------
    def add_members(self, ledger_id: str, names: List[str]) -> List[str]:
        """加入成員，回傳實際新加入的名字。"""
        added = []
        with self._lock, self._conn:
            for name in names:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO members (ledger_id, name) VALUES (?, ?)", (ledger_id, name)
                )
                if cur.rowcount:
                    added.append(name)
        return added

    def remove_member(self, ledger_id: str, name: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM members WHERE ledger_id = ? AND name = ?", (ledger_id, name))
        return cur.rowcount > 0

    def members(self, ledger_id: str) -> List[str]:
        rows = self._conn.execute(
            "SELECT name FROM members WHERE ledger_id = ? ORDER BY rowid", (ledger_id,)
        ).fetchall()
        return [r[0] for r in rows]

    # ---- entries -------------------------------------------------------
    def add_entry(
        self,
        ledger_id: str,
        payer: str,
        amount: int,
        note: str,
        shares: Dict[str, int],
        created_by: str,
        currency: str = "TWD",
        original_amount: Optional[Decimal] = None,
        rate: Decimal = Decimal(1),
        category: str = "other",
    ) -> int:
        """新增一筆帳，回傳本帳本內的流水號。"""
        with self._lock, self._conn:
            (seq,) = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM entries WHERE ledger_id = ?", (ledger_id,)
            ).fetchone()
            cur = self._conn.execute(
                """INSERT INTO entries
                   (ledger_id, seq, payer, amount, note, created_by, currency, original_amount, rate, category)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ledger_id, seq, payer, amount, note, created_by, currency,
                    None if original_amount is None else str(original_amount), str(rate), category,
                ),
            )  # fmt: skip
            self._conn.executemany(
                "INSERT INTO shares (entry_id, name, amount) VALUES (?, ?, ?)",
                [(cur.lastrowid, name, share) for name, share in shares.items()],
            )
        return int(seq)

    def delete_entry(self, ledger_id: str, seq: int) -> Optional[Entry]:
        entry = self.get_entry(ledger_id, seq)
        if entry is None:
            return None
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM entries WHERE ledger_id = ? AND seq = ?", (ledger_id, seq))
        return entry

    def get_entry(self, ledger_id: str, seq: int) -> Optional[Entry]:
        entries = self.entries(ledger_id, seq=seq)
        return entries[0] if entries else None

    def entries(self, ledger_id: str, seq: Optional[int] = None) -> List[Entry]:
        sql = """
            SELECT e.seq, e.payer, e.amount, e.note, e.currency, e.original_amount, e.rate, e.category,
                   e.created_at, e.created_by, s.name, s.amount
            FROM entries e JOIN shares s ON s.entry_id = e.id
            WHERE e.ledger_id = ?
        """
        params: list = [ledger_id]
        if seq is not None:
            sql += " AND e.seq = ?"
            params.append(seq)
        rows = self._conn.execute(sql + " ORDER BY e.seq, s.rowid", params).fetchall()
        result: Dict[int, Entry] = {}
        for seq_, payer, amount, note, cur, orig, rate, cat, created_at, created_by, name, share in rows:
            if seq_ not in result:
                result[seq_] = Entry(
                    seq=seq_, payer=payer, amount=amount, note=note, shares={}, currency=cur,
                    original_amount=None if orig is None else Decimal(orig), rate=Decimal(rate),
                    category=cat, created_at=created_at, created_by=created_by,
                )  # fmt: skip
            result[seq_].shares[name] = share
        return list(result.values())

    def clear(self, ledger_id: str) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM entries WHERE ledger_id = ?", (ledger_id,))
        return cur.rowcount

    def close(self) -> None:
        self._conn.close()
