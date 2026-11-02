"""Вход, меню, общая проверка доступа и восстановление сессии."""
import asyncio
import logging
from collections import defaultdict

from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from messenger.keyboards import keyboards
from services.user_service import UserService

from services.results import Codes
from core.models import Role

logger = logging.getLogger("cunitar.handlers")


# Матрица «действие → роли» (паспорт, раздел 8, 13 действий)
ACTION_ROLES: dict[str, set[str]] = {
    "book": {"student"},
    "cancel": {"student"},
    "my_bookings": {"student"},
    "queue_join": {"student"},
    "queue_leave": {"student"},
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
    await state.clear()
    user = UserService.get_by_messenger_id(event.from_user.id)
    if not user or not user.get("is_active"):
        if isinstance(event, CallbackQuery):
            await event.answer("доступ закрыт", show_alert=True)
        else:
            await event.answer("доступ закрыт")
        return
    target = event.message if isinstance(event, CallbackQuery) else event
    if isinstance(event, CallbackQuery):
        await event.answer()
    if target:
        await target.answer(text, reply_markup=keyboards.main_menu(user["role"]))


class ActionMiddleware(BaseMiddleware):
    """Guard для всех событий; сериализация действий пользователя и сброс после рестарта."""
    def __init__(self):
        self.sessions = set()
        self.locks = defaultdict(asyncio.Lock)

    async def __call__(self, handler, event, data):
        try:
            if not await guard(event.from_user.id):
                if isinstance(event, CallbackQuery):
                    await event.answer("доступ закрыт", show_alert=True)
                else:
                    await event.answer("доступ закрыт")
                return
            adapter = data["adapter"]
            # Подтверждение обрабатываем до блокировки: ask_confirm ждёт этот callback.
            if isinstance(event, CallbackQuery) and (event.data or "").startswith("confirm:") and event.data != "confirm:back":
                resolved = adapter.resolve_confirm(event)
                await event.answer("Ответ принят" if resolved else "Подтверждение устарело")
                return
            user_id = event.from_user.id
            async with self.locks[user_id]:
                state = data["state"]
                command = (next(iter((event.text or "").split(maxsplit=1)), "").split("@")[0]
                           if isinstance(event, Message) else "")
                if user_id not in self.sessions:
                    self.sessions.add(user_id)
                    if command not in ("/start", "/menu") and not await state.get_state():
                        await show_menu(event, state, "сессия прервана, начните заново")
                        return
                return await handler(event, data)
        except Exception:
            logger.exception("handler failed: user=%s", event.from_user.id)
            # Ошибка одного update не завершает polling.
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
        await show_menu(callback, state, "сессия прервана, начните заново")

    return router
