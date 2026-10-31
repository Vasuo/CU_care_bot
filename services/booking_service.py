"""
Сервис бронирования (BookingService).
Ответственность: Васко.

TODO (Васко): заменить заглушки на реальные операции с БД.
"""

from __future__ import annotations

from typing import Any, Optional

from .results import Codes, Result


class BookingService:
    """Заглушка BookingService (Васко).

    Интегрируется с SlotService (свободные слоты) и WaitlistService.
    """

    @staticmethod
    def book(user_id: int, slot_id: int, comment: Optional[str] = None) -> Result:
        """Записаться на слот."""
        # TODO (Васко): real DB + slot occupancy check
        return Result(code=Codes.BOOKED, data={"user_id": user_id, "slot_id": slot_id})

    @staticmethod
    def cancel(booking_id: int, user_id: int, now: Any = None) -> Result:
        """Отменить запись. CLOSED, если позже лимита (час)."""
        # TODO (Васко): time check + DB
        return Result(code=Codes.CLOSED, data={"booking_id": booking_id})

    @staticmethod
    def resend_if_not_notified(booking_id: int, user_id: int) -> bool:
        """Если notified=false -> отправить подтверждение, set_notified(true)."""
        # TODO (Васко): flag check + resend + update
        return False

    @staticmethod
    def get_by_user(user_id: int) -> list[dict[str, Any]]:
        """Список записей пользователя."""
        return []
