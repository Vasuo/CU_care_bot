"""Тексты UI персонала; бизнес-отказы делегируются render Васко."""
from services.results import render as render_result
from messenger.student_view import local_date

TEXT = {
    "slots": "Мои слоты:",
    "empty": "Список пуст.",
    "interval": "Отправьте начало и конец через ; в формате ГГГГ-ММ-ДД ЧЧ:ММ. Время — в часовом поясе бота.",
    "bulk": "Отправьте через ;: ID специалиста; первая дата; последняя дата; начало дня; конец дня; длительность в минутах; дни недели (1–7 через запятую). Даты: ГГГГ-ММ-ДД, время: ЧЧ:ММ.",
    "upload": "Отправьте файл со списками (до 10 МБ).",
    "unavailable": "Обработка файла или другой необходимый сервис пока не подключён.",
    "admins": "Администраторы:",
    "busy": "Сценарий уже открыт. Завершите его или вернитесь в меню.",
}

def render(code, data=None):
    data = data or {}
    if code in TEXT:
        return TEXT[code]
    if code == "slot":
        return f"№{data['id']} · {local_date(data['start_at'])} — {local_date(data['end_at'])} · {data['status']}"
    if code == "admin_row":
        return f"{data['id']} · {data.get('full_name', '')}"
    if code == "bulk_result":
        return f"Создано: {data['created']}. Всего результатов: {data['total']}."
    return render_result(code, data)
