"""Репозиторий логов. Реализация: Иван. Сигнатуры в CONTRACT.md."""
from __future__ import annotations

from typing import Any

from db.database import Database


class RepoLogs:
    def __init__(self, db: Database):
        self.db = db

    def log_action(
        self,
        actor_id: int | None,
        action: str,
        entity: str | None = None,
        entity_id: int | None = None,
        details: str | None = None,
    ) -> None:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def list_uploads(self, limit: int = 10) -> list[dict[str, Any]]:
        raise NotImplementedError("Иван: см. CONTRACT.md")