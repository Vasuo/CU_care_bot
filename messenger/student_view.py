"""Тексты экранов студента; бизнес-коды делегируются render Васко."""
from datetime import datetime
from zoneinfo import ZoneInfo
from services.results import render as render_result
from services.settings import settings

TEXT = {
    "test": "Опрос отменён. Нажмите «Пропустить», чтобы выбрать специалиста вручную.",
    "filters": "Выберите специалиста и время. Приём ведут только психологи.",
    "slots": "Выберите слот:",
    "comment": "Напишите комментарий или нажмите «Без комментария».",
    "bookings": "Мои записи:",
    "queue": "Очередь:",
    "empty": "Список пуст.",
    "no_slots": "По выбранным условиям свободного времени нет.",
    "slot_changed": "Время выбранного слота изменилось. Проверьте расписание и выберите время заново.",
    "no_slots_or_queue": "По выбранным условиям нет свободного времени и вариантов для очереди. Измените фильтры или проверьте позже.",
    "unavailable": "Это действие временно недоступно. Попробуйте позже или вернитесь в главное меню.",
    "busy": "Вы уже начали запись. Продолжите её или вернитесь в главное меню.",
    "bookings_empty": "У вас пока нет предстоящих записей. Выберите удобное время или откройте историю.",
    "history": "История записей:",
    "history_empty": "В истории пока нет записей.",
    "queue_empty": "Вы пока не состоите в очереди. Если подходящее время занято, можно записаться в очередь при выборе времени.",
    "cancel_prompt": "Отменить эту запись?",
    "unexpected": "Не удалось выполнить действие. Откройте меню и проверьте результат перед повторной попыткой.",
    "stale": "Этот экран устарел. Текущий ввод сохранён: продолжите на последнем экране или откройте актуальный список кнопкой ниже.",
    "booking_next": "Посмотреть запись или вернуться в меню:",
}

STATUS = {"booked": "Записаны", "confirmed": "Подтверждено", "cancelled": "Отменено",
          "completed": "Завершено", "no_show": "Не состоялось", "waiting": "В очереди",
          "offered": "Предложено место", "accepted": "Предложение принято", "expired": "Ожидание завершено",
          "free": "Свободно", "closed": "Закрыто"}
TYPES = {"mentor": "Наставник", "psychologist": "Психолог", "all": "Все типы"}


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
    if code == "page":
        return f"Страница {data['page']} из {data['pages']}"
    if code == "selected_slot":
        return (f"Вы выбрали: {data.get('specialist', '')}\n"
                f"{TYPES.get(data.get('specialist_type'), '')}\n"
                f"{local_date(data.get('start_at'))} — {local_date(data.get('end_at'))}\n"
                f"Часовой пояс: {settings.TZ}.\n\n" + TEXT["comment"])
    if code == "slots_page":
        return f"Выберите время. Страница {data['page']} из {data['pages']}:"
    if code == "RECOMMENDATION":
        return render_result(code, {**data, "recommendation": TYPES.get(data.get("recommendation"), "Все типы")})
    if code == "question":
        return str(data["text"])
    if code == "row":
        kind = TYPES.get(data.get("specialist_type"), "")
        status = STATUS.get(data.get("status"), "")
        return f"{local_date(data.get('start_at'))} · {data.get('specialist', '')}\n{kind} · {status}"
    if code == "queue_row":
        position = data.get("position")
        suffix = f"Ваша позиция: {position}" if data.get("status") == "waiting" and position is not None else "Ожидайте уведомления о дальнейших действиях."
        return render("row", data) + "\n" + suffix
    if code in TEXT:
        return TEXT[code]
    return render_result(code, data)
