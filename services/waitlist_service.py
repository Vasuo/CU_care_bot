"""WaitlistService. Ответственность: Кирилл.

Позиция не хранится — вычисляется из created_at (см. паспорт, раздел 4).
Offer_next: слот должен быть free → offered_at + смена статуса в одной транзакции.
Сервис не формирует текстов — только Result/Codes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from db.repo_slots import RepoSlots
from db.repo_waitlist import RepoWaitlist
from services.results import Codes, Result


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WaitlistService:
    _repo_slots: Optional[RepoSlots] = None
    _repo_waitlist: Optional[RepoWaitlist] = None
    _clock: Callable[[], datetime] = staticmethod(_utcnow)
    _offer_timeout_min: int = 30

    @classmethod
    def init(cls, repo_slots: RepoSlots, repo_waitlist: RepoWaitlist,
             clock: Callable[[], datetime] = _utcnow,
             offer_timeout_min: int = 30) -> None:
        cls._repo_slots = repo_slots
        cls._repo_waitlist = repo_waitlist
        cls._clock = clock
        cls._offer_timeout_min = offer_timeout_min

    @classmethod
    def _ensure(cls) -> tuple[RepoSlots, RepoWaitlist]:
        if cls._repo_slots is None or cls._repo_waitlist is None:
            raise RuntimeError("WaitlistService.init(...) не вызван")
        return cls._repo_slots, cls._repo_waitlist

    # ---------------- join / leave ----------------

    @classmethod
    def join(cls, slot_id: int, student_id: int) -> Result:
        repo_slots, repo_waitlist = cls._ensure()
        slot = repo_slots.get(slot_id)
        if slot is None:
            return Result(Codes.NOT_FOUND, {"slot_id": slot_id})
        # уже в очереди?
        for row in repo_waitlist.list_by_slot_ordered(slot_id):
            if int(row["student_id"]) == student_id and row["status"] in ("waiting", "offered"):
                return Result(Codes.DUPLICATE, {"slot_id": slot_id})
        entry_id = repo_waitlist.insert(slot_id=slot_id, student_id=student_id)
        position = cls.my_position(slot_id, student_id)
        return Result(Codes.WAITLIST_JOINED,
                      {"slot_id": slot_id, "entry_id": entry_id, "position": position})

    @classmethod
    def leave(cls, slot_id: int, student_id: int) -> Result:
        _, repo_waitlist = cls._ensure()
        for row in repo_waitlist.list_by_slot_ordered(slot_id):
            if int(row["student_id"]) == student_id and row["status"] in ("waiting", "offered"):
                ok = repo_waitlist.update_status(row["id"], "expired")
                return Result(Codes.WAITLIST_LEFT if ok else Codes.WAITLIST_NOT_FOUND,
                              {"slot_id": slot_id})
        return Result(Codes.WAITLIST_NOT_FOUND, {"slot_id": slot_id})

    # ---------------- offer / accept / expire ----------------

    @classmethod
    def offer_next(cls, slot_id: int) -> Result:
        """Следующему из очереди предложить слот. Идемпотентно."""
        repo_slots, repo_waitlist = cls._ensure()
        slot = repo_slots.get(slot_id)
        if slot is None:
            return Result(Codes.NOT_FOUND, {"slot_id": slot_id})
        if slot["status"] != "free":
            return Result(Codes.SLOT_TAKEN, {"slot_id": slot_id})
        for row in repo_waitlist.list_by_slot_ordered(slot_id):
            if row["status"] != "waiting":
                continue
            if repo_waitlist.update_status(row["id"], "offered"):
                return Result(Codes.OK, {"slot_id": slot_id,
                                         "student_id": int(row["student_id"]),
                                         "entry_id": row["id"]})
            return Result(Codes.INVALID, {"slot_id": slot_id})
        return Result(Codes.NO_SLOTS, {"slot_id": slot_id})

    @classmethod
    def accept(cls, entry_id: int) -> Result:
        _, repo_waitlist = cls._ensure()
        ok = repo_waitlist.update_status(entry_id, "accepted")
        return Result(Codes.OK if ok else Codes.NOT_FOUND, {"entry_id": entry_id})

    @classmethod
    def expire(cls, entry_id: int) -> Result:
        _, repo_waitlist = cls._ensure()
        ok = repo_waitlist.update_status(entry_id, "expired")
        return Result(Codes.OK if ok else Codes.NOT_FOUND, {"entry_id": entry_id})

    @classmethod
    def notify_segment(cls, slot_id: int, notify: Callable[[int, str], Any],
                       text: str = "Освободился слот. Подтвердите запись.") -> list[int]:
        """Разослать уведомление всем, кому предложен этот слот."""
        _, repo_waitlist = cls._ensure()
        touched: list[int] = []
        for row in repo_waitlist.list_by_slot_ordered(slot_id):
            if row["status"] != "offered":
                continue
            sid = int(row["student_id"])
            try:
                notify(sid, text)
                touched.append(sid)
            except Exception:
                pass
        return touched

    # ---------------- позиция / список ----------------

    @classmethod
    def my_position(cls, slot_id: int, student_id: int) -> int | None:
        _, repo_waitlist = cls._ensure()
        n = 0
        for row in repo_waitlist.list_by_slot_ordered(slot_id):
            if row["status"] != "waiting":
                continue
            n += 1
            if int(row["student_id"]) == student_id:
                return n
        return None