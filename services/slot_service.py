"""SlotService. Ответственность: Кирилл (create/edit/delete/bulk_create),
close — Васко (каскад + notify callback). Каркас минимальный.

Не импортирует messenger/handlers. Уведомление передаётся через notify: Callable.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable, Optional

from core.slots import BulkTemplate, SlotService as DomainSlotService
from db.repo_bookings import RepoBookings
from db.repo_slots import RepoSlots
from services.results import Codes, Result

logger = logging.getLogger(__name__)


class SlotService:
    _repo_slots: Optional[RepoSlots] = None
    _repo_bookings: Optional[RepoBookings] = None
    _domain: Optional[DomainSlotService] = None

    @classmethod
    def init(cls, repo_slots: RepoSlots, repo_bookings: RepoBookings, repo_users: Any = None,
             clock: Callable[[], datetime] | None = None,
             tz: str = "Europe/Moscow") -> None:
        cls._repo_slots = repo_slots
        cls._repo_bookings = repo_bookings
        if clock is None:
            from datetime import timezone
            clock = lambda: datetime.now(timezone.utc)
        cls._domain = DomainSlotService(repo_slots, repo_bookings, clock,
                                        repo_users=repo_users, tz=tz)

    @classmethod
    def _ensure(cls) -> tuple[RepoSlots, RepoBookings]:
        if cls._repo_slots is None or cls._repo_bookings is None:
            raise RuntimeError("SlotService.init(...) не вызван")
        return cls._repo_slots, cls._repo_bookings

    @classmethod
    def _domain_service(cls) -> DomainSlotService:
        cls._ensure()
        if cls._domain is None:
            raise RuntimeError("SlotService.init(...) не вызван")
        return cls._domain

    # ---------------- Кирилл: create/edit/delete/bulk_create ----------------

    @classmethod
    def create(cls, specialist_id: int, start_at: datetime, end_at: datetime,
               created_by: int | None = None) -> Result:
        outcome = cls._domain_service().create(specialist_id, start_at, end_at, created_by)
        return Result(outcome.code, outcome.data)

    @classmethod
    def edit(cls, slot_id: int, start_at: datetime, end_at: datetime,
             force: bool = False) -> Result:
        outcome = cls._domain_service().edit(slot_id, start_at, end_at, force=force)
        return Result(outcome.code, outcome.data)

    @classmethod
    def delete(cls, slot_id: int) -> Result:
        outcome = cls._domain_service().delete(slot_id)
        return Result(outcome.code, outcome.data)

    @classmethod
    def bulk_create(cls, template: BulkTemplate) -> list[Result]:
        return [Result(result.code, result.data)
                for result in cls._domain_service().bulk_create(template)]

    @classmethod
    def list_free(cls, **filters: Any) -> list[dict[str, Any]]:
        repo_slots, _ = cls._ensure()
        return repo_slots.list_free(**filters)

    # ---------------- Васко: close с каскадом + notify ----------------

    @classmethod
    def close(cls, slot_id: int, notify: Callable[[int, str], Any] | None = None) -> Result:
        """Закрыть слот: каскадно отменить активные брони, уведомить затронутых
        и очередь со статусом 'offered'. notify(student_id, text) — после смены статуса.
        """
        repo_slots, repo_bookings = cls._ensure()

        # 1) каскад: отменить активные брони
        touched: list[int] = []
        for b in repo_bookings.list_active_by_slot(slot_id):
            if repo_bookings.update_status(b["id"], "cancelled"):
                touched.append(int(b["student_id"]))

        # 2) закрыть слот
        if not repo_slots.close(slot_id):
            return Result(Codes.NOT_FOUND, {"slot_id": slot_id})

        # 3) уведомить отменённых студентов
        if notify is not None:
            for sid in touched:
                try:
                    notify(sid, "Ваша запись отменена: слот закрыт специалистом.")
                except Exception:
                    pass

        # 4) уведомить очередь: только тех, кому уже был предложен слот (offered)
        if notify is not None:
            from services.waitlist_service import WaitlistService  # ленивый импорт
            try:
                WaitlistService.notify_offered(
                    slot_id, notify,
                    text="Слот закрыт специалистом. Предложение отменено.",
                )
            except Exception:
                # Очередь может быть недоступна, но закрытие слота уже выполнено.
                logger.exception("Waitlist notification failed for slot_id=%s", slot_id)

        return Result(Codes.OK, {"slot_id": slot_id, "touched": touched})
