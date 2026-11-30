"""WaitlistService. Ответственность: Кирилл.

Позиция не хранится — вычисляется из created_at (см. паспорт, раздел 4).
Offer_next: слот должен быть free → offered_at + смена статуса в одной транзакции.
Сервис не формирует текстов — только Result/Codes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional, Awaitable

from core.waitlist import WaitlistService as DomainWaitlistService
from db.repo_slots import RepoSlots
from db.repo_waitlist import RepoWaitlist
from services.results import Codes, Result


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WaitlistService:
    _service: DomainWaitlistService | None = None
    _notify: Optional[Callable[[int, str], Awaitable[Any]]] = None

    @classmethod
    def init(cls, repo_slots: RepoSlots, repo_waitlist: RepoWaitlist,
             clock: Callable[[], datetime] = _utcnow,
             offer_timeout_min: int = 30, repo_bookings: Any = None,
             notify: Callable[[int, str], Awaitable[Any]] | None = None) -> None:
        cls._notify = notify
        cls._service = DomainWaitlistService(repo_waitlist, repo_slots, repo_bookings,
                                             clock, offer_timeout_min)

    @classmethod
    def _ensure(cls) -> DomainWaitlistService:
        if cls._service is None:
            raise RuntimeError("WaitlistService.init(...) не вызван")
        return cls._service

    # ---------------- join / leave ----------------

    @classmethod
    def join(cls, slot_id: int, student_id: int) -> Result:
        return cls._result(cls._ensure().join(student_id, slot_id))

    @classmethod
    def leave(cls, slot_id: int, student_id: int) -> Result:
        return cls._result(cls._ensure().leave(student_id, slot_id))

    # ---------------- offer / accept / expire ----------------

    @classmethod
    def offer_next(cls, slot_id: int) -> Result:
        service = cls._ensure()
        result = service.offer_next(slot_id)
        if result.code == Codes.NOT_FOUND and service.repo_slots.get_by_id(slot_id) is not None:
            result = type(result)(Codes.NO_SLOTS, result.data)
        return cls._result(result)

    @classmethod
    def accept(cls, entry_id: int) -> Result:
        return cls._result(cls._ensure().accept(entry_id))

    @classmethod
    def expire(cls, entry_id: int) -> Result:
        return cls._result(cls._ensure().expire(entry_id))

    @classmethod
    def notify_segment(cls, slot_id: int, notify: Callable[[int, str], Any] | None = None,
                       text: str | None = None) -> list[int]:
        # Compatibility arguments are ignored: delivery and message text belong in handlers.
        return cls._ensure().notify_segment(slot_id)

    @classmethod
    async def notify_offered(cls, slot_id: int,
                             notify: Callable[[int, str], Awaitable[Any]] | None = None,
                             text: str = "") -> list[int]:
        notify = notify or cls._notify
        if notify is None:
            return []
        rows = cls._ensure().repo_waitlist.list_offered_by_slot(slot_id)
        delivered: list[int] = []
        for row in rows:
            student_id = int(row["student_id"])
            try:
                await notify(student_id, text)
                delivered.append(student_id)
            except Exception:
                continue
        return delivered

    # ---------------- позиция / список ----------------

    @classmethod
    def my_position(cls, slot_id: int, student_id: int) -> int | None:
        return cls._ensure().my_position(student_id, slot_id)

    @classmethod
    def list_my(cls, student_id: int):
        return cls._ensure().list_my(student_id)

    @staticmethod
    def _result(result: Any) -> Result:
        return Result(result.code, result.data)
