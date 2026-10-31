"""
Результаты действий сервисов (Result-коды).
Ответственность: Васко.

TODO (Васко): реализовать render() — маппинг кодов в тексты.
До тех пор — заглушка, возвращающая текст в формате "[RESULT: <code>]".
Handler-ы НЕ должны содержать тексты ошибок: всё только через render().
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class Result:
    """Единый тип результата работы сервиса."""
    code: str
    data: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None

    def ok(self) -> bool:
        return self.code.startswith(("OK_", "SUCCESS_"))

    def __str__(self) -> str:
        return f"Result(code={self.code!r}, data={self.data!r})"


# ---------------- Результат-коды ----------------

class Codes:
    # Пользователь / доступ
    USER_NOT_FOUND = "USER_NOT_FOUND"
    USER_INACTIVE = "USER_INACTIVE"
    ACCESS_DENIED = "ACCESS_DENIED"

    # Тест / фильтры
    TEST_SKIPPED = "TEST_SKIPPED"
    RECOMMENDATION = "RECOMMENDATION"
    NO_SLOTS = "NO_SLOTS"

    # Слоты / бронирование
    BOOKED = "BOOKED"
    SLOT_TAKEN = "SLOT_TAKEN"
    SLOT_BUSY = "SLOT_BUSY"
    DUPLICATE = "DUPLICATE"
    CLOSED = "CLOSED"
    BOOKING_FAILED = "BOOKING_FAILED"

    # Очередь
    WAITLIST_JOINED = "WAITLIST_JOINED"
    WAITLIST_NOT_FOUND = "WAITLIST_NOT_FOUND"
    WAITLIST_LEFT = "WAITLIST_LEFT"

    # Ошибки адаптера / доставки
    DELIVERY_FAILED = "DELIVERY_FAILED"

    # Админ / загрузки
    UPLOAD_SUCCESS = "UPLOAD_SUCCESS"
    UPLOAD_FAILED = "UPLOAD_FAILED"
    BULK_CREATE_OK = "BULK_CREATE_OK"
    BULK_CREATE_ERROR = "BULK_CREATE_ERROR"

    # Общее
    UNKNOWN = "UNKNOWN"


# ---------------- render (заглушка Васко) ----------------

def render(code: str, data: Optional[dict[str, Any]] = None) -> str:
    """
    Преобразовать Result-код в текст ответа.
    TODO (Васко): заменить на реальную маппинг-таблицу.
    """
    # Заглушка — явно помечаем, что требует реализации
    text = f"[RESULT CODE: {code}]"
    if data:
        text += f" | data={data}"
    return text
