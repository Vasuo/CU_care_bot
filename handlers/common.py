"""
Общие handlers: guard (Васко) + /start -> проверка -> меню.

Здесь же — FSM + сценарий восстановления после рестарта (неделя 1).
"""

from __future__ import annotations

import logging

import aiogram
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from ..messenger.adapters import MessengerAdapter
from ..messenger.keyboards import Callback, keyboards
from ..services import UserService
from ..services.results import Codes, render

logger = logging.getLogger("cunitar.handlers")


# ================= Guard (Васко) =================

async def guard(user_id: int) -> bool:
    """
    Guard (Васко): проверять доступ каждого действия, включая callback'ы.
    Возвращает True — доступ разрешён, False — запрещено.
    TODO (Васко): заменить на реальную проверку из БД.
    """
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("is_active"))


# ================= ================

@router.message(lambda m: m.text == "/start", handler="start")
async def start_handler(message: Message, state: FSMContext, adapter: MessengerAdapter) -> None:
    """
    /start -> UserService.get_by_messenger_id -> меню по роли.
    Если нет/неактивен -> «доступ закрыт».
    """
    user = UserService.get_by_messenger_id(message.from_user.id)

    if not user or not user.get("is_active"):
        await message.answer("доступ закрыт")
        return

    role = user.get("role", "student")
    text = f"Привет, {message.from_user.first_name}! Ваша роль: {role}.\nВыберите действие:"
    await message.answer(text, reply_markup=keyboards.main_menu(role))


# ================= ================

@router.callback(lambda c: c.data == Callback.MENU_MY_BOOKINGS, handler="my_bookings")
async def my_bookings_handler(callback: CallbackQuery, state: FSMState, adapter: MessengerAdapter) -> None:
    """«Мои записи» — пока заглушка (неделя 2)."""
    if not await guard(callback.from_user.id):
        await callback.answer("доступ закрыт", show_alert=True)
        return
    await callback.answer("ЗАГЛУШКА: мои записи (неделя 2, Владимир)")


@router.callback(lambda c: c.data == Callback.MENU_QUEUE, handler="queue_handler")
async def queue_handler(callback: CallbackQuery, state: FSMState, adapter: MessengerAdapter) -> None:
    """«Очередь» — пока заглушка (неделя 2)."""
    if not await guard(callback.from_user.id):
        await callback.answer("доступ закрыт", show_alert=True)
        return
    await callback.answer("ЗАГЛУШКА: очередь (неделя 2, Владимир)")


# ================= FSM: восстановление после рестарта =================

@router.callback(lambda c: c.data.startswith(Callback.MENU_BACK))
@router.callback(lambda c: c.data.startswith(Callback.CONFIRM_BACK))
async def back_to_menu(callback: CallbackQuery, state: FSMContext) -> None:
    """Возврат в меню / отмена действия."""
    await callback.answer("возврат в меню")
    await callback.message.answer("В главном меню", reply_markup=keyboards.main_menu("student"))
    await state.clear()


# TODO (Владимир): добавить обработчики confirm:yes / confirm:no (ask_confirm) на неделе 2.
