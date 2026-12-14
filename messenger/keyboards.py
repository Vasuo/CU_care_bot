"""
Клавиатуры бота.
Ответственность недели 1.

Требования:
- Меню: «Записаться», «Мои записи», «Очередь».
- Фильтры: тип (наставник/психолог/все), специалист (по умолчанию «все»), время (по умолчанию
  «все», ближайший месяц).
- Слоты: список кнопок + «Показать ещё» (пагинация page:N).
- «Мои записи»: «Отменить», «Записаться ещё раз».
- «Очередь»: «Выйти из очереди».
- Подтверждение: «Да»/«Нет».
- Админ: «Загрузить списки», «Создать слоты», «Отчёты», «Админы».
- Inline и reply — по месту; callback_data уникальны и парсятся в handler'ах.

Callback_data префиксы:
- slot:123
- page:2
- cancel:45
- confirm:yes / confirm:no
- back
- filters:filter
"""

from __future__ import annotations

from typing import Any


class Callback:
    """Утилитный класс для генерации callback_data."""

    # Меню
    MENU_BACK = "menu:back"
    MENU_BOOK = "menu:book"
    MENU_MY_BOOKINGS = "menu:my_bookings"
    MENU_QUEUE = "menu:queue"

    # Запись / фильтры
    START_TEST = "action:start_test"
    SKIP_TEST = "action:skip_test"
    FILTER_TYPE = "filter:type"
    FILTER_SPECIALIST = "filter:specialist"
    FILTER_TIME = "filter:time"
    FILTER_APPLY = "filter:apply"
    FILTER_RESET = "filter:reset"

    # Слоты
    SLOT_SELECT = "slot:select"
    SLOT_PAGE = "page"
    SLOT_SHOW_MORE = "slot:show_more"

    # Мои записи
    MY_BOOKING_CANCEL = "booking:cancel"
    MY_BOOKING_RETRY = "booking:retry"
    MY_BOOKINGS_BACK = "menu:back"

    # Очередь
    QUEUE_LEAVE = "queue:leave"
    QUEUE_BACK = "menu:back"

    # Подтверждение
    CONFIRM_YES = "confirm:yes"
    CONFIRM_NO = "confirm:no"
    CONFIRM_BACK = "confirm:back"

    # Админ
    ADMIN_UPLOAD = "admin:upload"
    ADMIN_CREATE_SLOTS = "admin:create_slots"
    ADMIN_REPORTS = "admin:reports"
    ADMIN_USERS = "admin:users"
    ADMIN_BACK = "menu:back"


# ================= ================


class Keyboards:
    """Утилитный экземпляр клавиатур."""

    def main_menu(self, role: str = "student") -> Any:
        """Главное меню по роли (reply или inline)."""
        import aiogram.types as at

        if role == "admin":
            return self._admin_menu()
        if role == "specialist":
            return at.ReplyKeyboardMarkup(
                keyboard=[[at.KeyboardButton(text="Мои слоты")]], resize_keyboard=True)
        # Меню студента
        kb = [[at.KeyboardButton(text="Записаться"), at.KeyboardButton(text="Мои записи"),
               at.KeyboardButton(text="Очередь")]]
        return at.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

    def _admin_menu(self) -> Any:
        import aiogram.types as at

        return at.InlineKeyboardMarkup(inline_keyboard=[
            [at.InlineKeyboardButton(text="Загрузить списки", callback_data=Callback.ADMIN_UPLOAD),
             at.InlineKeyboardButton(text="Создать слоты", callback_data=Callback.ADMIN_CREATE_SLOTS)],
            [at.InlineKeyboardButton(text="Отчёты", callback_data=Callback.ADMIN_REPORTS),
             at.InlineKeyboardButton(text="Админы", callback_data=Callback.ADMIN_USERS)],
        ])

    # ---------------- подтверждение ----------------

    def confirm_keyboard(self, token: str | None = None) -> Any:
        """Подтверждение: «Да»/«Нет»."""
        import aiogram.types as at

        return at.InlineKeyboardMarkup(inline_keyboard=[
            [at.InlineKeyboardButton(text="Да", callback_data=f"confirm:{token}:yes" if token else Callback.CONFIRM_YES),
             at.InlineKeyboardButton(text="Нет", callback_data=f"confirm:{token}:no" if token else Callback.CONFIRM_NO)],
        ])

    def skip_test_keyboard(self) -> Any:
        import aiogram.types as at
        return at.InlineKeyboardMarkup(inline_keyboard=[[
            at.InlineKeyboardButton(text="Пропустить", callback_data=Callback.SKIP_TEST)]])

    def test_question_keyboard(self, options, token):
        import aiogram.types as at
        rows = [[at.InlineKeyboardButton(text=text, callback_data=f"test:answer:{token}:{index}")]
                for index, text in enumerate(options)]
        rows.append([at.InlineKeyboardButton(text="Пропустить", callback_data=Callback.SKIP_TEST)])
        return at.InlineKeyboardMarkup(inline_keyboard=rows)

    # ---------------- фильтры ----------------

    # Запись к наставнику отключена в v1; тип mentor сохранён на будущее.
    def filters_keyboard(self, specialist_filter: str = "all", time_filter: str = "all", specialists=None, type_filter="all") -> Any:
        """Фильтры: специалист / время / применить / сброс (тип — только психолог)."""
        import aiogram.types as at

        rows = []
        seen = set()
        for row in specialists or []:
            sid = row.get("specialist_id")
            if sid is not None and sid not in seen:
                seen.add(sid)
                rows.append([at.InlineKeyboardButton(text=("✓ " if str(sid) == str(specialist_filter) else "") + str(row.get("specialist", "Специалист")), callback_data=f"filter:specialist:{sid}")])
        mark = lambda selected, label: ("✓ " if selected else "") + label
        return at.InlineKeyboardMarkup(inline_keyboard=rows + [
            [at.InlineKeyboardButton(text=mark(type_filter == "psychologist", "Психолог"), callback_data=f"{Callback.FILTER_TYPE}:psychologist"),
             at.InlineKeyboardButton(text=mark(specialist_filter == "all", "Все специалисты"), callback_data=f"{Callback.FILTER_SPECIALIST}:all")],
            [at.InlineKeyboardButton(text=mark(time_filter == "all", "Любое время"), callback_data=f"{Callback.FILTER_TIME}:all")],
            [at.InlineKeyboardButton(text=mark(time_filter == "next_month", "Ближайший месяц"), callback_data=f"{Callback.FILTER_TIME}:next_month"),
             at.InlineKeyboardButton(text="Показать время", callback_data=Callback.FILTER_APPLY)],
            [at.InlineKeyboardButton(text="Сбросить", callback_data=Callback.FILTER_RESET)],
            [at.InlineKeyboardButton(text="В главное меню", callback_data=Callback.MENU_BACK)],
        ])

    # ---------------- слоты ----------------

    def slots_page_keyboard(self, slots: list[dict[str, Any]], page: int, total_pages: int, specialist: str = "all") -> Any:
        """Список слотов + «Показать ещё» (пагинация)."""
        import aiogram.types as at

        rows = []
        for slot in slots:
            slot_id = slot.get("id", 0)
            specialist_name = slot.get("specialist", "неизвестно")
            date = slot.get("date", "")
            time = slot.get("time", "")

            label = f"{specialist_name} · {date} {time}"
            rows.append([at.InlineKeyboardButton(text=label, callback_data=f"{Callback.SLOT_SELECT}:{slot_id}")])

        # Пагинация
        if total_pages > 1:
            prev_page = max(1, page - 1)
            next_btn = []
            if page < total_pages:
                next_btn = [at.InlineKeyboardButton(text="Далее →", callback_data=f"{Callback.SLOT_PAGE}:{page + 1}")]
            previous = [at.InlineKeyboardButton(text="← Назад", callback_data=f"{Callback.SLOT_PAGE}:{prev_page}")] if page > 1 else []
            rows.append(previous + next_btn)
            rows.append([at.InlineKeyboardButton(text="Сбросить фильтры", callback_data=Callback.FILTER_RESET)])

        rows.extend([[at.InlineKeyboardButton(text="Изменить фильтры", callback_data="filter:back")],
                     [at.InlineKeyboardButton(text="В главное меню", callback_data=Callback.MENU_BACK)]])
        return at.InlineKeyboardMarkup(inline_keyboard=rows)

    # ---------------- мои записи ----------------

    def my_bookings_keyboard(self, bookings: list[dict[str, Any]], *, history: bool = False, page=1, pages=1) -> Any:
        """Список записей с кнопками «Отменить» / «Записаться ещё раз»."""
        import aiogram.types as at

        rows = []
        for booking in bookings:
            booking_id = booking.get("id", 0)
            specialist = booking.get("specialist", "неизвестно")
            date = booking.get("date", "")
            status = booking.get("status", "unknown")

            # В истории бывают прошедшие записи с ещё не обновлённым статусом.
            if not history and status in {"booked", "confirmed"}:
                rows.append([at.InlineKeyboardButton(text=f"Отменить: {specialist} · {date}", callback_data=f"{Callback.MY_BOOKING_CANCEL}:{booking_id}")])
            else:
                rows.append([at.InlineKeyboardButton(text=f"Выбрать новое время: {specialist}", callback_data=f"booking:new:{booking_id}")])

        rows += self.page_buttons(f"booking:list:{'history' if history else 'upcoming'}", page, pages)
        rows.extend([[at.InlineKeyboardButton(text="Записаться", callback_data=Callback.MENU_BOOK)],
                     [at.InlineKeyboardButton(text="Предстоящие записи", callback_data=Callback.MENU_MY_BOOKINGS),
                      at.InlineKeyboardButton(text="История", callback_data="booking:history")],
                     [at.InlineKeyboardButton(text="В главное меню", callback_data=Callback.MENU_BACK)]])
        return at.InlineKeyboardMarkup(inline_keyboard=rows)

    # ---------------- очередь ----------------

    def queue_keyboard(self) -> Any:
        """Очередь: «Выйти из очереди» + назад."""
        import aiogram.types as at

        return at.InlineKeyboardMarkup(inline_keyboard=[
            [at.InlineKeyboardButton(text="Выйти из очереди", callback_data=Callback.QUEUE_LEAVE)],
            [at.InlineKeyboardButton(text="В главное меню", callback_data=Callback.MENU_BACK)],
        ])

    def comment_keyboard(self, token=None):
        return self._buttons([("Без комментария", f"comment:skip:{token}" if token else "comment:skip"),
                              ("Выбрать другое время", "comment:back")])

    def queue_join_keyboard(self, rows, page=1, pages=1):
        from messenger.student_view import local_date
        keyboard = self._buttons([("В очередь: " + str(r.get("specialist", "Специалист")) + " · " + local_date(r.get("start_at")), f"queue:join:{r['id']}") for r in rows])
        keyboard.inline_keyboard[-1:-1] = self.page_buttons("queue:choices", page, pages)
        return keyboard

    def no_slots_keyboard(self):
        return self._buttons([("Изменить фильтры", "filter:back"),
                              ("Сбросить фильтры", "filter:reset")])

    def queue_entries_keyboard(self, rows, page=1, pages=1):
        from messenger.student_view import local_date
        buttons = []
        for r in rows:
            label = str(r.get("specialist", "Специалист")) + " · " + local_date(r.get("start_at"))
            if r.get("status") == "offered":
                buttons.append((f"Принять: {label}", f"queue:accept:{r['slot_id']}"))
            buttons.append((f"Выйти: {label}", f"queue:leave:{r['slot_id']}"))
        keyboard = self._buttons(buttons)
        keyboard.inline_keyboard[-1:-1] = self.page_buttons("queue:list", page, pages)
        return keyboard

    def page_buttons(self, prefix, page, pages):
        from aiogram.types import InlineKeyboardButton
        buttons = []
        if page > 1:
            buttons.append(InlineKeyboardButton(text="← Назад", callback_data=f"{prefix}:{page - 1}"))
        if page < pages:
            buttons.append(InlineKeyboardButton(text="Далее →", callback_data=f"{prefix}:{page + 1}"))
        return [buttons] if buttons else []

    def _buttons(self, buttons):
        import aiogram.types as at
        return at.InlineKeyboardMarkup(inline_keyboard=[
            [at.InlineKeyboardButton(text=text, callback_data=data)] for text, data in
            buttons + [("В главное меню", Callback.MENU_BACK)]])

    def staff_back(self):
        return self._buttons([])

    def report_types(self):
        return self._buttons([
            ("Посещаемость", "admin:report:attendance"),
            ("Загрузка слотов", "admin:report:slot_load"),
            ("Очередь", "admin:report:queue_length"),
            ("Отмены", "admin:report:cancellations"),
        ])

    def staff_slots(self, slots, page=1, pages=1):
        from messenger.student_view import local_date
        buttons = [("Создать слот", "staff:create")]
        for slot in slots:
            label = local_date(slot.get("start_at"))
            if slot["status"] == "free":
                buttons.extend([(f"Изменить: {label}", f"staff:edit:{slot['id']}"),
                                (f"Удалить: {label}", f"staff:delete:{slot['id']}")])
            elif slot["status"] == "booked":
                buttons.append((f"Закрыть: {label}", f"staff:close:{slot['id']}"))
        keyboard = self._buttons(buttons)
        keyboard.inline_keyboard[-1:-1] = self.page_buttons("staff:page", page, pages)
        return keyboard

    # ---------------- админ ----------------

    def admin_keyboard(self) -> Any:
        """Админ-панель: «Загрузить списки», «Создать слоты», «Отчёты», «Админы»."""
        import aiogram.types as at

        return at.InlineKeyboardMarkup(inline_keyboard=[
            [at.InlineKeyboardButton(text="Загрузить списки", callback_data=Callback.ADMIN_UPLOAD),
             at.InlineKeyboardButton(text="Создать слоты", callback_data=Callback.ADMIN_CREATE_SLOTS)],
            [at.InlineKeyboardButton(text="Отчёты", callback_data=Callback.ADMIN_REPORTS),
             at.InlineKeyboardButton(text="Админы", callback_data=Callback.ADMIN_USERS)],
        ])


# ================= ================

keyboards = Keyboards()
