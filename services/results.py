"""Result-коды и render. Ответственность: Васко.

Единственный источник пользовательских текстов ошибок.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class Result:
    code: str
    data: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None

    def ok(self) -> bool:
        return self.code.startswith(("OK_", "SUCCESS_"))

    def __str__(self) -> str:
        return f"Result(code={self.code!r}, data={self.data!r})"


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
    NOT_FOUND = "NOT_FOUND"
    INVALID = "INVALID"
    FORBIDDEN = "FORBIDDEN"

    # Очередь
    WAITLIST_JOINED = "WAITLIST_JOINED"
    WAITLIST_NOT_FOUND = "WAITLIST_NOT_FOUND"
    WAITLIST_LEFT = "WAITLIST_LEFT"

    # Адаптер / доставка
    DELIVERY_FAILED = "DELIVERY_FAILED"

    # Админ
    UPLOAD_SUCCESS = "UPLOAD_SUCCESS"
    UPLOAD_FAILED = "UPLOAD_FAILED"
    BULK_CREATE_OK = "BULK_CREATE_OK"
    BULK_CREATE_ERROR = "BULK_CREATE_ERROR"

    # Общее
    OK = "OK"
    UNKNOWN = "UNKNOWN"


RESULT_TEXT: dict[str, str] = {
    Codes.OK: "Готово.",
    Codes.USER_NOT_FOUND: "Пользователь не найден.",
    Codes.USER_INACTIVE: "Доступ закрыт: учётная запись неактивна.",
    Codes.ACCESS_DENIED: "Доступ закрыт.",

    Codes.TEST_SKIPPED: "Тест пропущен.",
    Codes.RECOMMENDATION: "Рекомендуем тип: {recommendation}.",
    Codes.NO_SLOTS: "Свободных слотов нет — можно встать в очередь.",

    Codes.BOOKED: "Вы записаны: {date}, {specialist}.",
    Codes.SLOT_TAKEN: "Слот уже занят, выберите другой.",
    Codes.SLOT_BUSY: "Слот занят, выберите другой.",
    Codes.DUPLICATE: "Вы уже записаны на этот слот.",
    Codes.CLOSED: "Запись закрыта.",
    Codes.BOOKING_FAILED: "Не удалось записаться, попробуйте позже.",
    Codes.NOT_FOUND: "Запись не найдена.",
    Codes.INVALID: "Некорректные данные.",
    Codes.FORBIDDEN: "Действие недоступно.",

    Codes.WAITLIST_JOINED: "Вы в очереди, позиция: {position}.",
    Codes.WAITLIST_NOT_FOUND: "В очереди на этот слот вас нет.",
    Codes.WAITLIST_LEFT: "Вы вышли из очереди.",

    Codes.DELIVERY_FAILED: "Не удалось доставить сообщение, повторим позже.",

    Codes.UPLOAD_SUCCESS: "Загрузка завершена: добавлено {added}, обновлено {updated}, ошибок {errors}.",
    Codes.UPLOAD_FAILED: "Загрузка не удалась.",
    Codes.BULK_CREATE_OK: "Создано слотов: {count}.",
    Codes.BULK_CREATE_ERROR: "Не удалось создать слоты.",

    Codes.UNKNOWN: "Неизвестный результат.",
}


def render(code: str, data: Optional[dict[str, Any]] = None) -> str:
    """Код → текст. data подставляется через format, отсутствующие поля — пустые."""
    template = RESULT_TEXT.get(code, RESULT_TEXT[Codes.UNKNOWN])
    if not data:
        # Безопасный проход: если в шаблоне есть {x}, а data нет — вернуть как есть
        try:
            return template.format()
        except (KeyError, IndexError):
            return template
    try:
        return template.format(**data)
    except (KeyError, IndexError):
        return template