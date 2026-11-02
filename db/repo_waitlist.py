"""Репозиторий очереди. Реализация: Иван. Сигнатуры в CONTRACT.md."""
from __future__ import annotations

from typing import Any

from db.database import Database


class RepoWaitlist:
    def __init__(self, db: Database):
        self.db = db

    def list_by_slot_ordered(self, slot_id: int) -> list[dict[str, Any]]:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def insert(self, **kw: Any) -> int:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def update_status(self, entry_id: int, status: str) -> bool:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def my_position(self, slot_id: int, student_id: int) -> int | None:
        raise NotImplementedError("Иван: см. CONTRACT.md")