"""Журналирование действий и просмотр загрузок."""
from __future__ import annotations

import sqlite3
from typing import Any

from db.database import get_connection


class RepoLogs:
    """Репозиторий логов. Принимает Database (main) или db_path (Иван)."""

    def __init__(self, db: Any):
        self.db_path: str | None = None if isinstance(db, sqlite3.Connection) else getattr(db, "db_path", db)

    def log_action(
        self,
        actor_id: int | None,
        action: str,
        entity: str | None = None,
        entity_id: int | None = None,
        details: str | None = None,
    ) -> None:
        with get_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO action_log(actor_id, action, entity, entity_id, details) "
                "VALUES (?, ?, ?, ?, ?)",
                (actor_id, action, entity, entity_id, details),
            )

    def list_uploads(self, limit: int = 10) -> list[dict]:
        if limit < 0:
            raise ValueError("limit не может быть отрицательным")
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM upload_log ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]


LogsRepository = RepoLogs