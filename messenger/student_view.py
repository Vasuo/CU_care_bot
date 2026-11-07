"""Тексты экранов студента; бизнес-коды делегируются render Васко."""
from datetime import datetime
from zoneinfo import ZoneInfo
from services.results import render as render_result
from services.settings import settings

TEXT = {
    "test": "TestService пока не подключён. Нажмите «Пропустить», чтобы выбрать тип вручную.",
    "filters": "Выберите тип, специалиста и время.",
    "slots": "Выберите слот:",
    "comment": "Напишите комментарий или нажмите «Без комментария».",
    "bookings": "Мои записи:",
    "queue": "Очередь:",
    "empty": "Список пуст.",
    "unavailable": "Этот сценарий ожидает подключения сервисного API команды.",
    "busy": "Сценарий уже открыт.",
}


def local_date(value):
    if not value:
        return ""
    date = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if date.tzinfo is None:
        from datetime import timezone
        date = date.replace(tzinfo=timezone.utc)
    return date.astimezone(ZoneInfo(settings.TZ)).strftime("%d.%m.%Y %H:%M")


def render(code, data=None):
    data = data or {}
    if code == "question":
        return str(data["text"])
    if code == "row":
        return f"{local_date(data.get('start_at'))} · {data.get('specialist', data.get('specialist_id', ''))} · {data.get('specialist_type', '')} · {data.get('status', '')}"
    if code in TEXT:
        return TEXT[code]
    return render_result(code, data)
