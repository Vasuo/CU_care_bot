"""Работа с листом ожидания."""
from __future__ import annotations

import sqlite3
from typing import Any
from db.database import connection, get_connection


class RepoWaitlist:
    """Репозиторий очереди. Принимает Database (main) или db_path (Иван)."""

    def __init__(self, db: Any):
        self.db_path: str | None = None if isinstance(db, sqlite3.Connection) else getattr(db, "db_path", db)

    def list_by_slot_ordered(self, slot_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM waitlist WHERE slot_id=? AND status='waiting' "
                "ORDER BY created_at, id",
                (slot_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_offered_by_slot(self, slot_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM waitlist WHERE slot_id=? AND status='offered' "
                "ORDER BY offered_at, id", (slot_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_by_id(self, entry_id: int) -> dict | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM waitlist WHERE id=?", (entry_id,)).fetchone()
            return dict(row) if row is not None else None

    def get_active(self, student_id: int, slot_id: int) -> dict | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM waitlist WHERE student_id=? AND slot_id=? "
                "AND status IN ('waiting','offered') ORDER BY created_at, id LIMIT 1",
                (student_id, slot_id),
            ).fetchone()
            return dict(row) if row is not None else None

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

    def update_status(self, entry_id: int, status: str, *,
                      expected_status: str | None = None, offered_at: str | None = None) -> bool:
        if not status:
            raise ValueError("status не должен быть пустым")
        with get_connection(self.db_path) as conn:
            if offered_at is not None:
                cur = conn.execute(
                    "UPDATE waitlist SET status=?, offered_at=? WHERE id=?"
                    + (" AND status=?" if expected_status else ""),
                    (status, offered_at, entry_id, expected_status)
                    if expected_status else (status, offered_at, entry_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE waitlist SET status=? WHERE id=?"
                    + (" AND status=?" if expected_status else ""),
                    (status, entry_id, expected_status) if expected_status else (status, entry_id),
                )
            return cur.rowcount == 1

    def first_waiting(self, slot_id: int) -> dict | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM waitlist WHERE slot_id=? AND status='waiting' "
                "ORDER BY created_at, id LIMIT 1", (slot_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def has_active_offer(self, slot_id: int) -> bool:
        with get_connection(self.db_path) as conn:
            return conn.execute(
                "SELECT 1 FROM waitlist WHERE slot_id=? AND status='offered' LIMIT 1",
                (slot_id,),
            ).fetchone() is not None

    def offer_next(self, slot_id: int, offered_at: str) -> dict | None:
        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM waitlist WHERE slot_id=? AND status='offered' "
                "ORDER BY offered_at, id LIMIT 1", (slot_id,),
            ).fetchone()
            if existing is not None:
                conn.commit()
                return dict(existing)
            slot = conn.execute("SELECT status FROM slots WHERE id=?", (slot_id,)).fetchone()
            if slot is None or slot["status"] != "free":
                conn.commit()
                return None
            first = conn.execute(
                "SELECT * FROM waitlist WHERE slot_id=? AND status='waiting' "
                "ORDER BY created_at, id LIMIT 1", (slot_id,),
            ).fetchone()
            if first is None:
                conn.commit()
                return None
            cur = conn.execute(
                "UPDATE waitlist SET status='offered', offered_at=? "
                "WHERE id=? AND status='waiting'", (offered_at, first["id"]),
            )
            if cur.rowcount != 1:
                conn.commit()
                return None
            row = conn.execute("SELECT * FROM waitlist WHERE id=?", (first["id"],)).fetchone()
            conn.commit()
            return dict(row)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def expire_offer(self, entry_id: int, offered_before: str) -> bool:
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE waitlist SET status='expired' WHERE id=? AND status='offered' "
                "AND offered_at IS NOT NULL AND offered_at<=?", (entry_id, offered_before),
            )
            return cur.rowcount == 1

    def list_expired_offers(self, cutoff: Any) -> list[dict]:
        """Офферы, истёкшие до cutoff (scheduler offer_timeout)."""
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM waitlist WHERE status='offered' AND offered_at < ? "
                "ORDER BY offered_at, id",
                (str(cutoff),),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_expired_before(self, cutoff: Any) -> int:
        """Удаляет expired-записи старше cutoff (scheduler cleanup_offers)."""
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "DELETE FROM waitlist WHERE status='expired' AND created_at < ?",
                (str(cutoff),),
            )
            return int(cur.rowcount)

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

    def position(self, student_id: int, slot_id: int) -> int | None:
        with get_connection(self.db_path) as conn:
            current = conn.execute(
                "SELECT created_at, id FROM waitlist WHERE slot_id=? AND student_id=? "
                "AND status='waiting' ORDER BY created_at, id LIMIT 1", (slot_id, student_id),
            ).fetchone()
            if current is None:
                return None
            row = conn.execute(
                "SELECT COUNT(*) + 1 AS position FROM waitlist WHERE slot_id=? "
                "AND status='waiting' AND (created_at<? OR (created_at=? AND id<?))",
                (slot_id, current["created_at"], current["created_at"], current["id"]),
            ).fetchone()
            return int(row["position"])

    def list_my(self, student_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM waitlist WHERE student_id=? ORDER BY created_at DESC, id DESC",
                (student_id,),
            ).fetchall()
            return [dict(row) for row in rows]


WaitlistRepository = RepoWaitlist
