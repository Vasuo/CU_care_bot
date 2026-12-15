"""Репозиторий пользователей. Совместим с main и версией Ивана.

- `RepoUsers(db)` — принимает Database или db_path.
- Возвращает dict с `messenger_id: int`, `active: bool`, `is_active: bool` (как ждёт main).
- Дополнительно: `create`, `update_active`, `list_by_role` (для seed_admin).
"""
from __future__ import annotations

import sqlite3
from typing import Any

from db.database import connection as get_connection


class RepoUsers:
    def __init__(self, db: Any):
        self.db_path: str | None = None if isinstance(db, sqlite3.Connection) else getattr(db, "db_path", db)

    # --- методы main ---

    def get(self, user_id: int) -> dict[str, Any] | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._decode(row)

    def get_by_messenger_id(self, messenger_id: int | str, conn=None) -> dict[str, Any] | None:
        if conn is not None:
            row = conn.execute(
                "SELECT * FROM users WHERE messenger_id = ?", (str(messenger_id),)
            ).fetchone()
            return self._decode(row)
        with get_connection(self.db_path) as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE messenger_id = ?", (str(messenger_id),)
            ).fetchone()
            return self._decode(row)

    def is_active(self, user_id: int) -> bool:
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT active FROM users WHERE id = ?", (user_id,)).fetchone()
            return bool(row and row["active"])

    @staticmethod
    def _decode(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        row = dict(row)
        row["messenger_id"] = int(row["messenger_id"])
        row["active"] = bool(row["active"])
        row["is_active"] = row["active"]  # совместимость с handler'ами Вовы
        return row

    # --- методы Ивана (для seed_admin) ---

    def get_by_id(self, user_id: int) -> dict[str, Any] | None:
        return self.get(user_id)

    def create(
        self,
        messenger_id: str | int,
        role: str,
        full_name: str,
        course: int | str | None = None,
        stream: str | None = None,
        active: bool = True,
        time_user_id: str | None = None,
        conn=None,
    ) -> int:
        if conn is not None:
            cur = conn.execute(
                "INSERT INTO users(messenger_id, time_user_id, role, full_name, course, stream, active) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(messenger_id), time_user_id, role, full_name, course, stream, int(active)),
            )
            return int(cur.lastrowid)
        with get_connection(self.db_path) as connection:
            cur = connection.execute(
                "INSERT INTO users(messenger_id, time_user_id, role, full_name, course, stream, active) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(messenger_id), time_user_id, role, full_name, course, stream, int(active)),
            )
            return int(cur.lastrowid)

    def update_profile(
        self,
        user_id: int,
        *,
        role: str,
        full_name: str,
        course: int | str | None = None,
        stream: str | None = None,
        active: bool = True,
        conn=None,
    ) -> bool:
        params = (role, full_name, course, stream, int(bool(active)), user_id)
        sql = (
            "UPDATE users SET role=?, full_name=?, course=?, stream=?, active=?, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?"
        )
        if conn is not None:
            return conn.execute(sql, params).rowcount == 1
        with get_connection(self.db_path) as connection:
            return connection.execute(sql, params).rowcount == 1

    def update_active(self, user_id: int, active: bool) -> bool:
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE users SET active = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (int(bool(active)), user_id),
            )
            return cur.rowcount == 1

    def set_time_user_id(self, user_id: int, time_user_id: str | None, conn=None) -> bool:
        sql = ("UPDATE users SET time_user_id=?, "
               "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?")
        params = (time_user_id or None, user_id)
        if conn is not None:
            return conn.execute(sql, params).rowcount == 1
        with get_connection(self.db_path) as connection:
            return connection.execute(sql, params).rowcount == 1

    def list_active_time_ids(self) -> list[str]:
        """Time ID всех активных пользователей — источник списка для поллинга."""
        with get_connection(self.db_path) as conn:
            return [r[0] for r in conn.execute(
                "SELECT time_user_id FROM users WHERE active=1 "
                "AND time_user_id IS NOT NULL AND time_user_id<>'' ORDER BY id")]

    def list_by_role(self, role: str, active_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM users WHERE role = ?"
        params: list[Any] = [role]
        if active_only:
            sql += " AND active = 1"
        sql += " ORDER BY full_name, id"
        with get_connection(self.db_path) as conn:
            return [self._decode(r) for r in conn.execute(sql, params).fetchall()]


UserRepository = RepoUsers