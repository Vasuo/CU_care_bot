"""Доменный сервис управления слотами.

Сервис возвращает коды и DTO, не знает о messenger/ и handlers/ и не собирает
пользовательские сообщения.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from core.models import SlotStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SlotResult:
    code: str
    data: dict[str, Any]

    def ok(self) -> bool:
        return self.code == "OK"


@dataclass(frozen=True)
class SlotDTO:
    id: int
    specialist_id: int
    specialist: str
    specialist_type: str
    start_at: datetime
    end_at: datetime
    status: str = SlotStatus.FREE.value


@dataclass(frozen=True)
class BulkTemplate:
    specialist_id: int
    date_start: date
    date_end: date
    time_start: time
    time_end: time
    duration_minutes: int
    weekdays: Iterable[int]
    created_by: int | None = None


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return _utc(value)
    text = str(value)
    return _utc(datetime.fromisoformat(text.replace("Z", "+00:00")))


class SlotService:
    def __init__(self, repo_slots: Any, repo_bookings: Any, clock: Callable[[], datetime],
                 repo_users: Any | None = None, tz: str = "Europe/Moscow") -> None:
        self.repo_slots = repo_slots
        self.repo_bookings = repo_bookings
        self.repo_users = repo_users
        self.clock = clock
        self.tz = ZoneInfo(tz)

    def create(self, specialist_id: int, start_at: datetime, end_at: datetime,
               created_by: int | None = None) -> SlotResult:
        start, end = _utc(start_at), _utc(end_at)
        if start >= end or start <= _utc(self.clock()):
            return SlotResult("INVALID", {"specialist_id": specialist_id})
        try:
            slot_id = self.repo_slots.create(
                specialist_id=specialist_id, start_at=start.isoformat(),
                end_at=end.isoformat(), status=SlotStatus.FREE.value,
                created_by=created_by,
            )
        except Exception:
            logger.exception("Failed to create slot for specialist_id=%s", specialist_id)
            return SlotResult("INVALID", {"specialist_id": specialist_id})
        return SlotResult("OK", {"slot_id": slot_id, "status": SlotStatus.FREE.value})

    def edit(self, slot_id: int, start_at: datetime, end_at: datetime,
             force: bool = False) -> SlotResult:
        slot = self.repo_slots.get_by_id(slot_id)
        if slot is None:
            return SlotResult("NOT_FOUND", {"slot_id": slot_id})
        start, end = _utc(start_at), _utc(end_at)
        if start >= end or start <= _utc(self.clock()):
            return SlotResult("INVALID", {"slot_id": slot_id})
        if _parse_datetime(slot["start_at"]) <= _utc(self.clock()):
            return SlotResult("FORBIDDEN", {"slot_id": slot_id})
        if slot["status"] == SlotStatus.BOOKED.value and not force:
            return SlotResult("FORBIDDEN", {"slot_id": slot_id})
        if slot["status"] == SlotStatus.CLOSED.value:
            return SlotResult("FORBIDDEN", {"slot_id": slot_id})
        if not self.repo_slots.edit(slot_id, start.isoformat(), end.isoformat()):
            return SlotResult("NOT_FOUND", {"slot_id": slot_id})
        return SlotResult("OK", {"slot_id": slot_id})

    def delete(self, slot_id: int) -> SlotResult:
        slot = self.repo_slots.get_by_id(slot_id)
        if slot is None:
            return SlotResult("NOT_FOUND", {"slot_id": slot_id})
        if slot["status"] != SlotStatus.FREE.value:
            return SlotResult("FORBIDDEN", {"slot_id": slot_id})
        if not self.repo_slots.delete(slot_id):
            return SlotResult("FORBIDDEN", {"slot_id": slot_id})
        return SlotResult("OK", {"slot_id": slot_id})

    def list_free(self, filters: dict[str, Any] | None = None, **kwargs: Any) -> list[SlotDTO]:
        query = dict(filters or {})
        query.update(kwargs)
        now = _utc(self.clock())
        query.setdefault("from_at", now.isoformat())
        query.setdefault("to_at", (now + timedelta(days=30)).isoformat())
        rows = self.repo_slots.list_free(query)
        result: list[SlotDTO] = []
        for row in rows:
            name = row.get("specialist") or row.get("specialist_name") or ""
            user_id = row.get("specialist_user_id")
            if self.repo_users is not None and user_id is not None:
                user = self.repo_users.get_by_id(user_id)
                if user:
                    name = user.get("full_name", name)
            result.append(SlotDTO(
                id=int(row["id"]), specialist_id=int(row["specialist_id"]),
                specialist=name, specialist_type=row.get("specialist_type", ""),
                start_at=_parse_datetime(row["start_at"]).astimezone(self.tz),
                end_at=_parse_datetime(row["end_at"]).astimezone(self.tz),
                status=row.get("status", SlotStatus.FREE.value),
            ))
        return result

    def bulk_create(self, template: BulkTemplate) -> list[SlotResult]:
        if (template.date_start > template.date_end or template.duration_minutes <= 0
                or template.time_start >= template.time_end):
            return [SlotResult("INVALID", {"specialist_id": template.specialist_id})]
        weekdays = set(template.weekdays)
        if any(day not in range(7) for day in weekdays):
            return [SlotResult("INVALID", {"specialist_id": template.specialist_id})]

        candidates: list[tuple[datetime, datetime]] = []
        current_date = template.date_start
        duration = timedelta(minutes=template.duration_minutes)
        while current_date <= template.date_end:
            if current_date.weekday() in weekdays:
                start = datetime.combine(current_date, template.time_start, tzinfo=self.tz)
                boundary = datetime.combine(current_date, template.time_end, tzinfo=self.tz)
                while start + duration <= boundary:
                    candidates.append((_utc(start), _utc(start + duration)))
                    start += duration
            current_date += timedelta(days=1)

        if not candidates:
            return []
        period = {"from_at": min(start for start, _ in candidates).isoformat(),
                  "to_at": max(end for _, end in candidates).isoformat()}
        existing = self.repo_slots.list_by_specialist(template.specialist_id, period)
        occupied = [(_parse_datetime(row["start_at"]), _parse_datetime(row["end_at"]))
                    for row in existing if row.get("status") != SlotStatus.CLOSED.value]
        accepted: list[tuple[datetime, datetime]] = []
        results: list[SlotResult] = []
        inserts: list[dict[str, Any]] = []
        pending_indices: list[int] = []
        now = _utc(self.clock())
        for start, end in candidates:
            if start <= now:
                logger.info("Skipping past bulk slot: specialist_id=%s start_at=%s",
                            template.specialist_id, start.isoformat())
                results.append(SlotResult("INVALID", {"start_at": start.isoformat()}))
                continue
            collision = any(start < other_end and other_start < end
                            for other_start, other_end in occupied + accepted)
            if collision:
                logger.info("Skipping overlapping bulk slot: specialist_id=%s start_at=%s",
                            template.specialist_id, start.isoformat())
                results.append(SlotResult("CONFLICT", {"start_at": start.isoformat()}))
                continue
            accepted.append((start, end))
            pending_indices.append(len(results))
            results.append(SlotResult("PENDING", {"start_at": start.isoformat()}))
            inserts.append({"specialist_id": template.specialist_id,
                            "start_at": start.isoformat(), "end_at": end.isoformat(),
                            "status": SlotStatus.FREE.value, "created_by": template.created_by})
        try:
            ids = self.repo_slots.bulk_insert(inserts) if inserts else []
        except Exception:
            logger.exception("Bulk slot insertion failed for specialist_id=%s", template.specialist_id)
            return [SlotResult("INVALID", {"specialist_id": template.specialist_id})]
        for index, slot_id in zip(pending_indices, ids):
            results[index] = SlotResult("OK", {"slot_id": slot_id,
                                                "status": SlotStatus.FREE.value})
        return results
