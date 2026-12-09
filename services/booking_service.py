"""BookingService. Ответственность: Васко.

Работает поверх RepoSlots/RepoBookings (Иван). Сервис не формирует текстов —
возвращает Result с кодом из services.results.

Сигнатуры:
    BookingService.book(student_id, slot_id, comment) -> Result   (static, совместимо с Вовой)
    BookingService.cancel(student_id, booking_id) -> Result        (static)
    BookingService.resend_if_not_notified(booking_id, user_id) -> bool (static)
    BookingService.has_active(student_id, slot_id) -> bool          (static)
    BookingService.cancel_by_slot(slot_id) -> list[int]             (static, для SlotService.close)

Внутри — экземпляр `_Service` с DI репозиториев и clock.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from db.repo_bookings import RepoBookings
from db.repo_slots import RepoSlots
from services.results import Codes, Result


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class _Service:
    def __init__(
        self,
        repo_slots: RepoSlots,
        repo_bookings: RepoBookings,
        clock: Callable[[], datetime] = _utcnow,
        close_before_min: int = 60,
    ):
        self.repo_slots = repo_slots
        self.repo_bookings = repo_bookings
        self.clock = clock
        self.close_before_min = close_before_min

    # --- book ---
    def book(self, student_id: int, slot_id: int, comment: Optional[str] = None) -> Result:
        # Ранняя проверка дубля сохраняет приоритет кодов: DUPLICATE важнее
        # SLOT_TAKEN/CLOSED. Гонку закрывает book_atomic.
        if self.repo_bookings.get_active_by_student(student_id, slot_id):
            return Result(Codes.DUPLICATE, {"slot_id": slot_id})
        slot = self.repo_slots.get(slot_id)
        if slot is None:
            return Result(Codes.NOT_FOUND, {"slot_id": slot_id})
        start_at = _parse_dt(slot.get("start_at"))
        if start_at is None:
            return Result(Codes.INVALID, {"slot_id": slot_id})
        # Изменение Вовы по согласованию: сервис тоже отклоняет прошедшее время,
        # т.к. его могут вызвать без UI. Граница — начало слота, не конец.
        now = self.clock()
        if start_at <= now:
            return Result(Codes.CLOSED, {"slot_id": slot_id})
        try:
            # Занятие слота и вставка брони — одна транзакция. Компенсация через
            # repo_slots.release больше не нужна: при сбое откат делает репозиторий.
            # not_before повторяет проверку времени внутри того же UPDATE, что
            # занимает слот: между чтением выше и записью расписание могло измениться.
            status, booking_id = self.repo_bookings.book_atomic(
                slot_id=slot_id, student_id=student_id, comment=comment,
                not_before=now.isoformat(),
            )
        except Exception:
            return Result(Codes.BOOKING_FAILED, {"slot_id": slot_id})

        if status == "DUPLICATE":
            return Result(Codes.DUPLICATE, {"slot_id": slot_id})
        if status == "NOT_FOUND":
            return Result(Codes.NOT_FOUND, {"slot_id": slot_id})
        if status == "SLOT_TAKEN":
            return Result(Codes.SLOT_TAKEN, {"slot_id": slot_id})
        return Result(Codes.BOOKED, {"slot_id": slot_id, "booking_id": booking_id})

    # --- cancel ---
    def cancel(self, student_id: int, booking_id: int) -> Result:
        row = self.repo_bookings.get_by_id(booking_id) if hasattr(self.repo_bookings, "get_by_id") else None
        if row is None:
            return Result(Codes.NOT_FOUND, {"booking_id": booking_id})
        if row.get("student_id") != student_id:
            return Result(Codes.FORBIDDEN, {"booking_id": booking_id})
        # Изменение Вовы по согласованию: повтор отмены — успешный no-op.
        # Иначе старая отменённая запись могла освободить слот чужой новой брони.
        if row.get("status") == "cancelled":
            return Result(Codes.OK, {"booking_id": booking_id})
        if row.get("status") not in {"booked", "confirmed"}:
            return Result(Codes.CLOSED, {"booking_id": booking_id})
        slot = self.repo_slots.get(row["slot_id"])
        if slot is None:
            return Result(Codes.NOT_FOUND, {"slot_id": row["slot_id"]})
        start_at = _parse_dt(slot["start_at"])
        if start_at is not None:
            delta_min = (start_at - self.clock()).total_seconds() / 60
            if delta_min < self.close_before_min:
                return Result(Codes.CLOSED, {"slot_id": slot["id"]})
        # Условный переход и освобождение выполняются вместе в репозитории:
        # одной проверки status выше недостаточно при параллельных отменах.
        ok = self.repo_bookings.cancel_active_and_release(booking_id)
        if not ok:
            current = self.repo_bookings.get_by_id(booking_id)
            code = Codes.NOT_FOUND if current is None else Codes.OK if current["status"] == "cancelled" else Codes.CLOSED
            return Result(code, {"booking_id": booking_id})
        return Result(Codes.OK, {"booking_id": booking_id})

    def mark_reminded(self, booking_id: int) -> Result:
        ok = self.repo_bookings.mark_reminded(booking_id, self.clock())
        return Result(Codes.OK if ok else Codes.NOT_FOUND, {"booking_id": booking_id})

    def expire_unconfirmed(self, deadline: datetime) -> list[int]:
        touched: list[int] = []
        # Выборка по времени начала слота (deadline = now + CONFIRM_WINDOW_MIN).
        # Старый list_unconfirmed_before фильтровал по reminded_at и смешивал
        # напоминание с истечением; сам метод репозитория сохранён для тестов.
        for b in self.repo_bookings.list_unconfirmed_starting_before(deadline):
            if self.repo_bookings.update_status(b["id"], "cancelled"):
                # Слот истёкшей брони возвращается в пул свободных.
                self.repo_slots.release(int(b["slot_id"]))
                touched.append(int(b["student_id"]))
        return touched

    # --- confirm / decline ---
    def confirm(self, booking_id: int) -> Result:
        ok = self.repo_bookings.update_status(booking_id, "confirmed")
        return Result(Codes.OK if ok else Codes.NOT_FOUND, {"booking_id": booking_id})

    def decline(self, booking_id: int) -> Result:
        row = self.repo_bookings.get_by_id(booking_id) if hasattr(self.repo_bookings, "get_by_id") else None
        ok = self.repo_bookings.update_status(booking_id, "cancelled")
        if not ok:
            return Result(Codes.NOT_FOUND, {"booking_id": booking_id})
        # Отказ специалиста тоже возвращает слот в пул свободных.
        if row is not None:
            self.repo_slots.release(int(row["slot_id"]))
        return Result(Codes.OK, {"booking_id": booking_id})

    # --- cancel_by_slot ---
    def cancel_by_slot(self, slot_id: int) -> list[int]:
        touched: list[int] = []
        for b in self.repo_bookings.list_active_by_slot(slot_id):
            if self.repo_bookings.update_status(b["id"], "cancelled"):
                touched.append(int(b["student_id"]))
        return touched

    # --- resend ---
    def resend_if_not_notified(self, booking_id: int, user_id: int) -> bool:
        rows = self.repo_bookings.list_not_notified(user_id)
        for r in rows:
            if int(r["id"]) == booking_id:
                return True  # надо отправить; флаг notified ставит handler после успешной отправки
        return False


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        s = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


# ---------- Фасад со static-методами (совместимость с Вовой) ----------

class BookingService:
    _instance: Optional[_Service] = None

    @classmethod
    def init(cls, repo_slots: RepoSlots, repo_bookings: RepoBookings,
             clock: Callable[[], datetime] = _utcnow,
             close_before_min: int = 60) -> None:
        cls._instance = _Service(repo_slots, repo_bookings, clock=clock,
                                 close_before_min=close_before_min)

    @classmethod
    def _svc(cls) -> _Service:
        if cls._instance is None:
            raise RuntimeError("BookingService.init(...) не вызван")
        return cls._instance

    @staticmethod
    def mark_reminded(booking_id: int) -> Result:
        return BookingService._svc().mark_reminded(booking_id)

    @staticmethod
    def expire_unconfirmed(deadline: datetime) -> list[int]:
        return BookingService._svc().expire_unconfirmed(deadline)

    @staticmethod
    def book(student_id: int, slot_id: int, comment: Optional[str] = None) -> Result:
        return BookingService._svc().book(student_id, slot_id, comment)

    @staticmethod
    def cancel(student_id: int, booking_id: int) -> Result:
        return BookingService._svc().cancel(student_id, booking_id)

    @staticmethod
    def confirm(booking_id: int) -> Result:
        return BookingService._svc().confirm(booking_id)

    @staticmethod
    def decline(booking_id: int) -> Result:
        return BookingService._svc().decline(booking_id)

    @staticmethod
    def cancel_by_slot(slot_id: int) -> list[int]:
        return BookingService._svc().cancel_by_slot(slot_id)

    @staticmethod
    def resend_if_not_notified(booking_id: int, user_id: int) -> bool:
        return BookingService._svc().resend_if_not_notified(booking_id, user_id)