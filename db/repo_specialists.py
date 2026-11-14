"""Репозиторий профилей специалистов для импорта списков."""
from __future__ import annotations

from typing import Any

from db.database import connection as get_connection


class SpecialistRepository:
    def __init__(self, db: Any = None):
        self.db_path = getattr(db, "db_path", db)

    def get_by_user_id(self, user_id: int, conn=None) -> dict | None:
        if conn is not None:
            row = conn.execute(
                "SELECT * FROM specialists WHERE user_id=?", (user_id,)
            ).fetchone()
            return dict(row) if row else None
        with get_connection(self.db_path) as connection:
            row = connection.execute(
                "SELECT * FROM specialists WHERE user_id=?", (user_id,)
            ).fetchone()
            return dict(row) if row else None

    def create(self, user_id: int, specialist_type: str = "mentor", conn=None) -> int:
        if specialist_type not in ("mentor", "psychologist"):
            raise ValueError("Недопустимый тип специалиста")
        if conn is not None:
            cur = conn.execute(
                "INSERT INTO specialists(user_id, type) VALUES (?, ?)",
                (user_id, specialist_type),
            )
            return int(cur.lastrowid)
        with get_connection(self.db_path) as connection:
            cur = connection.execute(
                "INSERT INTO specialists(user_id, type) VALUES (?, ?)",
                (user_id, specialist_type),
            )
            return int(cur.lastrowid)


RepoSpecialists = SpecialistRepository
