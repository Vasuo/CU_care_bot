"""Репозиторий пользователей. Ответственность: Васко.

messenger_id в БД TEXT, наружу int.
"""
from __future__ import annotations

from typing import Any

from db.database import Database


class RepoUsers:
    def __init__(self, db: Database):
        self.db = db

    def get(self, user_id: int) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
        return self._decode(row)

    def get_by_messenger_id(self, messenger_id: int) -> dict[str, Any] | None:
        row = self.db.fetchone(
            "SELECT * FROM users WHERE messenger_id = ?", (str(messenger_id),)
        )
        return self._decode(row)

    def is_active(self, user_id: int) -> bool:
        row = self.db.fetchone("SELECT active FROM users WHERE id = ?", (user_id,))
        return bool(row and row["active"])

    @staticmethod
    def _decode(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        row = dict(row)
        row["messenger_id"] = int(row["messenger_id"])
        row["active"] = bool(row["active"])
        row["is_active"] = row["active"]  # совместимость с handler'ами Вовы
        return row