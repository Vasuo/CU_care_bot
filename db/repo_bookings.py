"""Репозиторий броней. Реализация: Иван. Сигнатуры в CONTRACT.md."""
from __future__ import annotations

from typing import Any

from db.database import Database


class RepoBookings:
    def __init__(self, db: Database):
        self.db = db

    def insert(self, **kw: Any) -> int:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def get_active_by_student(self, student_id: int, slot_id: int) -> dict[str, Any] | None:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def list_active_by_slot(self, slot_id: int) -> list[dict[str, Any]]:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def list_not_notified(self, student_id: int) -> list[dict[str, Any]]:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def update_status(self, booking_id: int, status: str) -> bool:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def set_notified(self, booking_id: int, value: bool) -> bool:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def mark_reminded(self, booking_id: int, when: "datetime") -> bool:
        raise NotImplementedError("Иван: см. CONTRACT.md")

    def list_unconfirmed_before(self, deadline: "datetime") -> list[dict[str, Any]]:
        raise NotImplementedError("Иван: см. CONTRACT.md")