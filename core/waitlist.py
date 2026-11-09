"""Domain service for waitlists; returns result objects and never sends messages."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from core.models import WaitlistStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WaitlistResult:
    code: str
    data: dict[str, Any]


@dataclass(frozen=True)
class WaitlistDTO:
    id: int
    slot_id: int
    student_id: int
    status: str
    created_at: datetime
    offered_at: datetime | None
    position: int | None


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _datetime(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _utc(value)
    return _utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


class WaitlistService:
    def __init__(self, repo_waitlist: Any, repo_slots: Any, repo_bookings: Any,
                 clock: Callable[[], datetime], offer_timeout_min: int = 30) -> None:
        if offer_timeout_min <= 0:
            raise ValueError("offer_timeout_min должен быть положительным")
        self.repo_waitlist = repo_waitlist
        self.repo_slots = repo_slots
        self.repo_bookings = repo_bookings
        self.clock = clock
        self.offer_timeout_min = offer_timeout_min

    def join(self, student_id: int, slot_id: int) -> WaitlistResult:
        slot = self.repo_slots.get_by_id(slot_id)
        if slot is None:
            return WaitlistResult("NOT_FOUND", {"slot_id": slot_id})
        if slot["status"] not in ("booked", "closed"):
            return WaitlistResult("FORBIDDEN", {"slot_id": slot_id})
        if self.repo_waitlist.get_active(student_id, slot_id) is not None:
            return WaitlistResult("DUPLICATE", {"slot_id": slot_id})
        try:
            entry_id = self.repo_waitlist.insert(slot_id=slot_id, student_id=student_id,
                                                 status=WaitlistStatus.WAITING.value)
        except Exception:
            # Covers a concurrent join protected by the database uniqueness constraint.
            if self.repo_waitlist.get_active(student_id, slot_id) is not None:
                return WaitlistResult("DUPLICATE", {"slot_id": slot_id})
            logger.exception("Could not join waitlist: slot_id=%s student_id=%s", slot_id, student_id)
            return WaitlistResult("INVALID", {"slot_id": slot_id})
        return WaitlistResult("WAITLIST_JOINED", {
            "slot_id": slot_id, "entry_id": entry_id,
            "position": self.repo_waitlist.position(student_id, slot_id),
        })

    def leave(self, student_id: int, slot_id: int) -> WaitlistResult:
        entry = self.repo_waitlist.get_active(student_id, slot_id)
        if entry is None:
            return WaitlistResult("WAITLIST_NOT_FOUND", {"slot_id": slot_id})
        if not self.repo_waitlist.update_status(entry["id"], WaitlistStatus.EXPIRED.value,
                                                expected_status=entry["status"]):
            return WaitlistResult("WAITLIST_NOT_FOUND", {"slot_id": slot_id})
        return WaitlistResult("WAITLIST_LEFT", {"slot_id": slot_id})

    def offer_next(self, slot_id: int) -> WaitlistResult:
        slot = self.repo_slots.get_by_id(slot_id)
        if slot is None:
            return WaitlistResult("NOT_FOUND", {"slot_id": slot_id})
        if slot["status"] != "free":
            return WaitlistResult("SLOT_TAKEN", {"slot_id": slot_id})
        offer = self.repo_waitlist.offer_next(slot_id, _utc(self.clock()).isoformat())
        if offer is None:
            return WaitlistResult("NOT_FOUND", {"slot_id": slot_id})
        return WaitlistResult("OK", {"slot_id": slot_id,
                                      "student_id": int(offer["student_id"]),
                                      "entry_id": int(offer["id"]),
                                      "offered_at": offer["offered_at"]})

    def accept(self, entry_id: int) -> WaitlistResult:
        if not self.repo_waitlist.update_status(entry_id, WaitlistStatus.ACCEPTED.value,
                                                expected_status=WaitlistStatus.OFFERED.value):
            return WaitlistResult("NOT_FOUND", {"entry_id": entry_id})
        return WaitlistResult("OK", {"entry_id": entry_id})

    def expire(self, entry_id: int) -> WaitlistResult:
        cutoff = (_utc(self.clock()) - timedelta(minutes=self.offer_timeout_min)).isoformat()
        if not self.repo_waitlist.expire_offer(entry_id, cutoff):
            return WaitlistResult("NOT_FOUND", {"entry_id": entry_id})
        return WaitlistResult("OK", {"entry_id": entry_id})

    def notify_segment(self, slot_id: int) -> list[int]:
        return [int(row["student_id"]) for row in self.repo_waitlist.list_by_slot_ordered(slot_id)
                if row["status"] == WaitlistStatus.WAITING.value]

    def my_position(self, student_id: int, slot_id: int) -> int | None:
        return self.repo_waitlist.position(student_id, slot_id)

    def list_my(self, student_id: int) -> list[WaitlistDTO]:
        result: list[WaitlistDTO] = []
        for row in self.repo_waitlist.list_my(student_id):
            result.append(WaitlistDTO(
                id=int(row["id"]), slot_id=int(row["slot_id"]),
                student_id=int(row["student_id"]), status=row["status"],
                created_at=_datetime(row["created_at"]), offered_at=_datetime(row.get("offered_at")),
                position=self.repo_waitlist.position(student_id, int(row["slot_id"]))
                if row["status"] == WaitlistStatus.WAITING.value else None,
            ))
        return result
