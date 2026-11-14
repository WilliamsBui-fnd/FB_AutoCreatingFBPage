"""Lưu danh sách Page vào SQLite (data/pages.db)."""

from __future__ import annotations

import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "pages.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    delegate_page_id TEXT NOT NULL UNIQUE,   -- Page ID dùng cho quảng cáo (Link Object ID)
    user_id          TEXT,                   -- USER_ID / profile.php?id=
    note             TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
)
"""

FIELDS = ("id", "name", "delegate_page_id", "user_id", "note", "created_at", "updated_at")


class ValidationError(Exception):
    pass


class DuplicateError(Exception):
    pass


class NotFoundError(Exception):
    pass


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute(SCHEMA)
    return c


@contextmanager
def _db():
    c = _conn()
    try:
        with c:  # tự commit, hoặc rollback nếu lỗi
            yield c
    finally:
        c.close()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _clean_id(value, label: str, required: bool) -> str | None:
    v = str(value or "").strip()
    v = re.sub(r"^o:", "", v)  # chấp nhận dán cả dạng o:123 từ CSV
    if not v:
        if required:
            raise ValidationError(f"Thiếu {label}.")
        return None
    if not re.fullmatch(r"\d{5,25}", v):
        raise ValidationError(f"{label} chỉ gồm chữ số (đang là: {v!r}).")
    return v


def _clean(data: dict) -> dict:
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValidationError("Thiếu tên Page.")
    return {
        "name": name,
        "delegate_page_id": _clean_id(data.get("delegate_page_id"), "delegatePageID", True),
        "user_id": _clean_id(data.get("user_id"), "USER_ID", False),
        "note": str(data.get("note") or "").strip() or None,
    }


def _row(r: sqlite3.Row) -> dict:
    return {k: r[k] for k in FIELDS}


def _duplicate_message(c: sqlite3.Connection, dpid: str) -> str:
    r = c.execute("SELECT name FROM pages WHERE delegate_page_id = ?", (dpid,)).fetchone()
    return f"delegatePageID {dpid} đã có trong danh sách" + (f": {r['name']}" if r else ".")


def list_pages() -> list[dict]:
    with _db() as c:
        rows = c.execute("SELECT * FROM pages ORDER BY name COLLATE NOCASE").fetchall()
    return [_row(r) for r in rows]


def create_page(data: dict) -> dict:
    p = _clean(data)
    now = _now()
    with _db() as c:
        try:
            cur = c.execute(
                "INSERT INTO pages (name, delegate_page_id, user_id, note, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (p["name"], p["delegate_page_id"], p["user_id"], p["note"], now, now),
            )
        except sqlite3.IntegrityError:
            raise DuplicateError(_duplicate_message(c, p["delegate_page_id"]))
        r = c.execute("SELECT * FROM pages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row(r)


def update_page(page_id: int, data: dict) -> dict:
    p = _clean(data)
    with _db() as c:
        try:
            cur = c.execute(
                "UPDATE pages SET name = ?, delegate_page_id = ?, user_id = ?, note = ?, updated_at = ?"
                " WHERE id = ?",
                (p["name"], p["delegate_page_id"], p["user_id"], p["note"], _now(), page_id),
            )
        except sqlite3.IntegrityError:
            raise DuplicateError(_duplicate_message(c, p["delegate_page_id"]))
        if cur.rowcount == 0:
            raise NotFoundError("Không tìm thấy Page.")
        r = c.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
    return _row(r)


def delete_page(page_id: int) -> None:
    with _db() as c:
        cur = c.execute("DELETE FROM pages WHERE id = ?", (page_id,))
        if cur.rowcount == 0:
            raise NotFoundError("Không tìm thấy Page.")
