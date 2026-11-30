"""Работа с записями студентов на слоты."""
from __future__ import annotations

import sqlite3
from typing import Any

from db.database import connection as get_connection


class RepoBookings:
    """Репозиторий броней. Принимает Database (main) или db_path (Иван)."""

    def __init__(self, db: Any):
        self.db_path: str | None = None if isinstance(db, sqlite3.Connection) else getattr(db, "db_path", db)

    def insert(self, **kw: Any) -> int:
        if not kw:
            raise ValueError("Не переданы поля записи")
        allowed = {"slot_id", "student_id", "status", "comment", "notified", "reminded_at"}
        unknown = set(kw) - allowed
        if unknown:
            raise ValueError(f"Неизвестные поля: {', '.join(sorted(unknown))}")
        columns = list(kw)
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                f"INSERT INTO bookings ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                [kw[k] for k in columns],
            )
            return int(cur.lastrowid)

    def get_by_id(self, booking_id: int) -> dict | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
            return dict(row) if row is not None else None

    def get_active_by_student(self, student_id: int, slot_id: int) -> dict | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM bookings WHERE student_id=? AND slot_id=? "
                "AND status IN ('booked','confirmed') ORDER BY id DESC LIMIT 1",
                (student_id, slot_id),
            ).fetchone()
            return dict(row) if row is not None else None

    def list_active_by_slot(self, slot_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM bookings WHERE slot_id=? "
                "AND status IN ('booked','confirmed') ORDER BY id",
                (slot_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_not_notified(self, student_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM bookings WHERE student_id=? AND notified=0 ORDER BY id",
                (student_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_status(self, booking_id: int, status: str) -> bool:
        if not status:
            raise ValueError("status не должен быть пустым")
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE bookings SET status=?, "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (status, booking_id),
            )
            return cur.rowcount == 1

    def set_notified(self, booking_id: int, value: bool) -> bool:
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE bookings SET notified=?, "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (int(bool(value)), booking_id),
            )
            return cur.rowcount == 1

    def cancel_active_and_release(self, booking_id: int) -> bool:
        """Отменяет только активную бронь и освобождает её слот атомарно."""
        with get_connection(self.db_path) as conn:
            changed = conn.execute(
                "UPDATE bookings SET status='cancelled', "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id=? AND status IN ('booked','confirmed')", (booking_id,))
            if changed.rowcount != 1:
                return False
            # Изменение Вовы по согласованию: освобождение в одной транзакции
            # с условной отменой. Повтор старой отмены не затронет новую бронь;
            # при другой активной брони слот также нельзя объявлять свободным.
            conn.execute(
                "UPDATE slots SET status='free', "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id=(SELECT slot_id FROM bookings WHERE id=?) AND status='booked' "
                "AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.slot_id=slots.id "
                "AND b.status IN ('booked','confirmed'))", (booking_id,))
            return True

    def mark_reminded(self, booking_id: int, when: Any) -> bool:
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE bookings SET reminded_at=?, "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (str(when), booking_id),
            )
            return cur.rowcount == 1

    def list_unconfirmed_before(self, deadline: Any) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM bookings WHERE status='booked' "
                "AND (reminded_at IS NULL OR reminded_at < ?)",
                (str(deadline),),
            ).fetchall()
            return [dict(r) for r in rows]



    # Дополнительные методы недели 2 (совместимы с API основной ветки).

    def create(
        self, slot_id: int, student_id: int, comment: str | None = None,
        notified: bool = False, conn=None,
    ) -> int:
        values = (slot_id, student_id, comment, int(bool(notified)))
        sql = (
            "INSERT INTO bookings(slot_id, student_id, comment, notified) "
            "VALUES (?, ?, ?, ?)"
        )
        if conn is not None:
            return int(conn.execute(sql, values).lastrowid)
        with get_connection(self.db_path) as connection:
            return int(connection.execute(sql, values).lastrowid)

    def get_by_slot(self, slot_id: int) -> list[dict]:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM bookings WHERE slot_id=? ORDER BY created_at, id",
                (slot_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def has_active(self, student_id: int, slot_id: int) -> bool:
        return self.get_active_by_student(student_id, slot_id) is not None

    def set_reminded(self, booking_id: int, when: Any) -> bool:
        return self.mark_reminded(booking_id, when)

    def find_unconfirmed_expired(self, deadline: Any) -> list[dict]:
        return self.list_unconfirmed_before(deadline)

    def cancel_by_slot(self, slot_id: int) -> list[int]:
        """Отменить активные брони слота и вернуть ID затронутых студентов."""
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT student_id FROM bookings WHERE slot_id=? "
                "AND status IN ('booked','confirmed') ORDER BY id",
                (slot_id,),
            ).fetchall()
            conn.execute(
                "UPDATE bookings SET status='cancelled', "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE slot_id=? AND status IN ('booked','confirmed')",
                (slot_id,),
            )
            return [int(row["student_id"]) for row in rows]


BookingRepository = RepoBookings
