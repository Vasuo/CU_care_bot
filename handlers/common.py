"""Вход, меню, общая проверка доступа и восстановление сессии."""
import asyncio
import logging
from collections import defaultdict

from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from messenger.keyboards import keyboards
from services.user_service import UserService
from handlers.ui import remove_buttons, retire_prompt, stale_notice

from services.results import Codes, render
from core.models import Role

logger = logging.getLogger("cunitar.handlers")


# Матрица «действие → роли» (паспорт, раздел 8, 13 действий)
ACTION_ROLES: dict[str, set[str]] = {
    "book": {"student"},
    "cancel": {"student"},
    "my_bookings": {"student"},
    "queue_join": {"student"},
    "queue_leave": {"student"},
    "queue_view": {"student"},
    "test_start": {"student"},
    "test_skip": {"student"},

    "slot_create": {"specialist", "admin"},
    "slot_edit": {"specialist", "admin"},
    "slot_delete": {"specialist", "admin"},
    "slot_close": {"specialist", "admin"},
    "specialist_bookings": {"specialist"},

    "view_all_bookings": {"admin"},
    "bulk_create": {"admin"},
    "upload_lists": {"admin"},
    "admins": {"admin"},
    "reports": {"admin"},
}


async def guard(user_id: int, action: str | None = None) -> bool:
    """Проверка доступа. Без action — только активность. С action — ещё и роль.

    Сигнатура совместима со старой (один аргумент), middleware продолжает работать.
    """
    user = UserService.get_by_messenger_id(user_id)
    if not user or not user.get("is_active"):
        return False
    if action is None:
        return True
    allowed = ACTION_ROLES.get(action)
    if allowed is None:
        return False
    return user.get("role") in allowed


async def show_menu(event, state, text="Выберите действие:"):
    data = await state.get_data()
    reference = data.get("ui_prompt")
    await state.clear()
    user = UserService.get_by_messenger_id(event.from_user.id)
    if not user or not user.get("is_active"):
        if reference:
            await remove_buttons(event, reference)
        if isinstance(event, CallbackQuery):
            await event.answer(render(Codes.ACCESS_DENIED), show_alert=True)
        else:
            await event.answer(render(Codes.ACCESS_DENIED))
        return
    target = event.message if isinstance(event, CallbackQuery) else event
    keyboard = keyboards.main_menu(user["role"])
    if isinstance(event, CallbackQuery):
        await event.answer()
        if target and (isinstance(keyboard, InlineKeyboardMarkup) or getattr(event.bot.session, "adapter", None) is not None):
            current = {"chat_id": target.chat.id, "message_id": target.message_id}
            if reference and reference != current:
                await remove_buttons(event, reference)
            try:
                await target.edit_text(text, reply_markup=keyboard)
                return
            except Exception:
                await remove_buttons(event, current)
                await target.answer(text, reply_markup=keyboard)
                return
    if reference:
        await remove_buttons(event, reference)
    if isinstance(event, CallbackQuery) and target:
        await remove_buttons(event, {"chat_id": target.chat.id, "message_id": target.message_id})
    if target:
        await target.answer(text, reply_markup=keyboard)


def event_action(event, state_name=None, state_data=None):
    """Имена действий — из существующей матрицы guard Васко."""
    value = (event.data or "") if isinstance(event, CallbackQuery) else (event.text or "")
    if isinstance(event, Message) and value.startswith("/admins@"):
        value = value.split("@", 1)[0]
    exact = {
        "Записаться": "test_start", "menu:book": "test_start", "action:start_test": "test_start",
        "action:skip_test": "test_skip", "Мои записи": "my_bookings", "menu:my_bookings": "my_bookings",
        "Очередь": "queue_view", "menu:queue": "queue_view", "Мои слоты": "slot_edit",
        "admin:upload": "upload_lists", "admin:create_slots": "bulk_create",
        "admin:reports": "reports", "admin:users": "admins", "/admins": "admins",
    }
    if value in exact:
        return exact[value]
    if isinstance(event, CallbackQuery) and state_name == "specialist:slot_form" and value.startswith(("staff:date:", "staff:duration:", "staff:save:", "staff:restart")):
        return "slot_create" if (state_data or {}).get("operation") == "create" else "slot_edit"
    for prefix, action in (("admin:report:", "reports"), ("admin:period:", "reports"), ("admin:bulk_", "bulk_create"), ("admin:template", "upload_lists"), ("staff:save:", "slot_edit"), ("staff:restart", "slot_edit"), ("staff:create", "slot_create"), ("staff:edit:", "slot_edit"),
                           ("staff:delete:", "slot_delete"), ("staff:delete_yes:", "slot_delete"),
                           ("staff:close:", "slot_close"), ("staff:close_yes:", "slot_close"),
                           ("staff:slots", "slot_edit"),
                           ("staff:page:", "slot_edit"), ("staff:date:", "slot_edit"), ("staff:duration:", "slot_edit"),
                           ("test:answer:", "test_start"), ("booking:cancel:", "cancel"), ("booking:cancel_yes:", "cancel"), ("booking:retry:", "book"),
                           ("booking:history", "my_bookings"), ("booking:list:", "my_bookings"), ("booking:new:", "book"),
                           ("queue:list:", "queue_leave"), ("queue:choices:", "queue_join"),
                           ("queue:join:", "queue_join"), ("queue:accept:", "queue_join"), ("queue:leave", "queue_leave"),
                           ("filter:", "book"), ("page:", "book"),
                           ("admin:report:", "reports"),
                           ("slot:select:", "book"), ("comment:", "book")):
        if isinstance(event, CallbackQuery) and value.startswith(prefix):
            return action
    if not isinstance(event, CallbackQuery):
        if state_name == "specialist:slot_form":
            return "slot_create" if (state_data or {}).get("operation") == "create" else "slot_edit"
        return {"student:comment": "book", "student:test": "test_start",
                "student:filters": "book", "admin:upload": "upload_lists",
                "admin:bulk_create": "bulk_create", "admin:report": "reports",
                "admin:report_period": "reports",
                "specialist:slot_form": "slot_edit", "specialist:delete_confirm": "slot_delete"}.get(state_name)
    return None


class ActionMiddleware(BaseMiddleware):
    """Guard для всех событий; сериализация действий пользователя и сброс после рестарта."""
    def __init__(self):
        self.sessions = set()
        self.locks = defaultdict(asyncio.Lock)

    async def __call__(self, handler, event, data):
        try:
            if not await guard(event.from_user.id, event_action(event, await data["state"].get_state(), await data["state"].get_data())):
                if isinstance(event, CallbackQuery):
                    await event.answer(render(Codes.ACCESS_DENIED), show_alert=True)
                else:
                    await event.answer(render(Codes.ACCESS_DENIED))
                return
            adapter = data["adapter"]
            # Подтверждение обрабатываем до блокировки: ask_confirm ждёт этот callback.
            if isinstance(event, CallbackQuery) and (event.data or "").startswith("confirm:") and event.data != "confirm:back":
                resolve = getattr(adapter, "resolve_confirm", None)
                resolved = resolve(event) if resolve else False
                await event.answer("Ответ принят" if resolved else "Подтверждение устарело")
                return
            user_id = event.from_user.id
            async with self.locks[user_id]:
                state = data["state"]
                # FSM middleware мог прочитать raw_state до ожидания блокировки.
                # Фильтры второго события должны видеть результат первого.
                data["raw_state"] = await state.get_state()
                command = (next(iter((event.text or "").split(maxsplit=1)), "").split("@")[0]
                           if isinstance(event, Message) else "")
                if user_id not in self.sessions:
                    self.sessions.add(user_id)
                    if command not in ("/start", "/menu") and not await state.get_state():
                        if isinstance(event, CallbackQuery):
                            await event.answer()
                            await stale_notice(event)
                        else:
                            await show_menu(event, state, "сессия прервана, начните заново")
                        return
                return await handler(event, data)
        except NotImplementedError:
            logger.warning("Service dependency not connected", exc_info=True)
            from messenger.student_view import render as render_student
            target = event.message if isinstance(event, CallbackQuery) else event
            if target:
                await target.answer(render_student("unavailable"))
            return None
        except Exception:
            logger.exception("handler failed: user=%s", event.from_user.id)
            # Действие могло уже сохраниться: не предлагаем слепой повтор.
            from messenger.student_view import render as render_student
            target = event.message if isinstance(event, CallbackQuery) else event
            try:
                if target:
                    await target.answer(render_student("unexpected"), reply_markup=keyboards.staff_back())
            except Exception:
                logger.warning("Unable to send failure notice")
            return None


def create_router():
    router = Router(name="common")

    @router.message(Command("start", "menu"))
    async def start(message: Message, state):
        await show_menu(message, state)

    @router.callback_query(F.data.in_({"menu:back", "confirm:back"}))
    async def back(callback: CallbackQuery, state):
        await show_menu(callback, state)

    return router


def create_fallback_router():
    router = Router(name="fallback")

    @router.message()
    async def fallback_message(message: Message, state):
        await show_menu(message, state, "сессия прервана, начните заново")

    @router.callback_query()
    async def fallback_callback(callback: CallbackQuery, state):
        await callback.answer()
        await stale_notice(callback)

    return router