"""Работа с листом ожидания."""
from __future__ import annotations

import sqlite3
from typing import Any

from db.database import get_connection


class RepoWaitlist:
    """Репозиторий очереди. Принимает Database (main) или db_path (Иван)."""

    def __init__(self, db: Any):
        self.db_path: str | None = None if isinstance(db, sqlite3.Connection) else getattr(db, "db_path", db)

    def list_by_slot_ordered(self, slot_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM waitlist WHERE slot_id=? ORDER BY created_at, id",
                (slot_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def insert(self, **kw: Any) -> int:
        if not kw:
            raise ValueError("Не переданы поля записи в лист ожидания")
        allowed = {"slot_id", "student_id", "status", "offered_at"}
        unknown = set(kw) - allowed
        if unknown:
            raise ValueError(f"Неизвестные поля: {', '.join(sorted(unknown))}")
        columns = list(kw)
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                f"INSERT INTO waitlist ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                [kw[k] for k in columns],
            )
            return int(cur.lastrowid)

    def update_status(self, entry_id: int, status: str) -> bool:
        if not status:
            raise ValueError("status не должен быть пустым")
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE waitlist SET status=? WHERE id=?", (status, entry_id)
            )
            return cur.rowcount == 1

    def my_position(self, slot_id: int, student_id: int) -> int | None:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT student_id FROM waitlist WHERE slot_id=? AND status='waiting' "
                "ORDER BY created_at, id", (slot_id,),
            ).fetchall()
            for pos, row in enumerate(rows, start=1):
                if row["student_id"] == student_id:
                    return pos
            return None


WaitlistRepository = RepoWaitlist