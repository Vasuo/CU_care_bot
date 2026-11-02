"""Репозиторий слотов. Реализация: Иван. Сигнатуры зафиксированы в CONTRACT.md."""
from __future__ import annotations

from typing import Any

from db.database import Database


class RepoSlots:
    def __init__(self, db: Database):
        self.db = db

    def try_book(self, slot_id: int) -> bool:
        """Атомарный захват: UPDATE ... WHERE status='free'. True если rowcount==1."""
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def list_free(self, **filters: Any) -> list[dict[str, Any]]:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def create(self, **kw: Any) -> int:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def close(self, slot_id: int) -> bool:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def get(self, slot_id: int) -> dict[str, Any] | None:
        raise NotImplementedError("Иван: см. CONTRACT.md")