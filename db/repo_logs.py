"""Журналирование действий и просмотр загрузок."""
from __future__ import annotations

import sqlite3
from typing import Any

import json

from db.database import connection as get_connection
from utils.logging import mask_details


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
        details: str | dict | None = None,
        conn=None,
    ) -> None:
        if isinstance(details, dict):
            self.log(actor_id, action, entity, entity_id, details, conn=conn)
            return
        if conn is not None:
            conn.execute(
                "INSERT INTO action_log(actor_id, action, entity, entity_id, details) "
                "VALUES (?, ?, ?, ?, ?)",
                (actor_id, action, entity, entity_id, details),
            )
            return
        with get_connection(self.db_path) as connection:
            connection.execute(
                "INSERT INTO action_log(actor_id, action, entity, entity_id, details) "
                "VALUES (?, ?, ?, ?, ?)",
                (actor_id, action, entity, entity_id, details),
            )


    def log(
        self,
        actor_id: int | None,
        action: str,
        entity: str | None = None,
        entity_id: int | None = None,
        details: dict | None = None,
        conn=None,
    ) -> int:
        payload = json.dumps(
            mask_details(details), ensure_ascii=False, separators=(",", ":")
        )
        sql = (
            "INSERT INTO action_log(actor_id, action, entity, entity_id, details) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        params = (actor_id, action, entity, entity_id, payload)
        if conn is not None:
            return int(conn.execute(sql, params).lastrowid)
        with get_connection(self.db_path) as connection:
            return int(connection.execute(sql, params).lastrowid)

    def log_cancellation(
        self, actor_id: int | None, booking_id: int,
        reason: str | None = None, conn=None,
    ) -> int:
        details = {"reason": reason} if reason else {}
        return self.log(
            actor_id, "booking_cancelled", "booking", booking_id,
            details, conn=conn,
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
