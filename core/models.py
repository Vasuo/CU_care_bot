"""Доменные модели и enum'ы. Ответственность: Васко."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Role(str, Enum):
    STUDENT = "student"
    SPECIALIST = "specialist"
    ADMIN = "admin"


class SlotStatus(str, Enum):
    FREE = "free"
    BOOKED = "booked"
    CLOSED = "closed"


class BookingStatus(str, Enum):
    BOOKED = "booked"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"
    COMPLETED = "completed"


class WaitlistStatus(str, Enum):
    WAITING = "waiting"
    OFFERED = "offered"
    ACCEPTED = "accepted"
    EXPIRED = "expired"


class SpecialistType(str, Enum):
    MENTOR = "mentor"
    PSYCHOLOGIST = "psychologist"


ACTIVE_BOOKING_STATUSES: frozenset[BookingStatus] = frozenset(
    {BookingStatus.BOOKED, BookingStatus.CONFIRMED}
)


@dataclass(frozen=True)
class User:
    id: int
    messenger_id: int
    role: Role
    full_name: str
    course: int | None
    stream: str | None
    active: bool


@dataclass(frozen=True)
class Slot:
    id: int
    specialist_id: int
    start_at: datetime
    end_at: datetime
    status: SlotStatus
    created_by: int | None


@dataclass(frozen=True)
class Booking:
    id: int
    slot_id: int
    student_id: int
    status: BookingStatus
    comment: str | None
    notified: bool


@dataclass(frozen=True)
class WaitlistEntry:
    id: int
    slot_id: int
    student_id: int
    status: WaitlistStatus
    offered_at: datetime | None
    created_at: datetime