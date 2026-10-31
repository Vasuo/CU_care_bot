"""
Student handlers (Владимир — мои задачи).
Неделя 2, пока ЗАГЛУШКИ — легко заменяются на реальную реализацию.

Заглушки:
  2.1. «Записаться» — тест -> фильтры -> слоты -> выбор -> book -> render
  2.2. «Мои записи» — список, отмена, повторная отправка (notified=false)
  2.3. «Очередь» — позиция, выход

Все ответы через render().
"""

from __future__ import annotations

import asyncio

import aiogram
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.filters import StateFilter

from ..messenger.keyboards import Callback, keyboards
from ..services.results import Codes, render


# ================= ================

@router.message(StateFilter("student:test"), handler="test_handler")
async def student_test(message: Message, state: FSMState) -> bool:
    """START: запись -> тест -> фильтры."""
    await message.answer("ЗАГЛУШКА (неделя 2, Владимир): сценарий записи")
    await state.set_state("student:filters")
    return True


@router.callback(Callback.START_TEST, handler="start_test")
async def start_test(callback: CallbackQuery, state: FSMState) -> None:
    """«Записаться» -> TestService.start (Васко)."""
    await callback.answer("ЗАГЛУШКА: TestService.start (Васко)")
    await callback.message.answer("ЗАГЛУШКА: тест/фильтры (неделя 2)")


# ================= ================

@router.callback(Callback.FILTER_APPLY, handler="apply_filters")
async def apply_filters(callback: CallbackQuery, state: FSMState) -> None:
    """Применить фильтры -> SlotService.list_free (неделя 2)."""
    await callback.answer("ЗАГЛУШКА: filters (неделя 2, Владимир)")


# ================= ================

@router.callback(Callback.SLOT_SELECT + ":", handler="select_slot")
async def select_slot(callback: CallbackQuery) -> None:
    """Выбор слота -> BookingService.book (неделя 2)."""
    await callback.answer("ЗАГЛУШКА: select slot (неделя 2)")


# ================= ================

@router.callback(Callback.MENU_MY_BOOKINGS, handler="my_bookings")
async def my_bookings(callback: CallbackQuery) -> None:
    """«Мои записи» (неделя 2, Владимир)."""
    await callback.answer("ЗАГЛУШКА: my bookings (неделя 2)")


# ================= ================

@router.callback(Callback.QUEUE_LEAVE, handler="queue_leave")
async def queue_leave(callback: CallbackQuery) -> None:
    """«Выйти из очереди» -> WaitlistService.leave (неделя 2)."""
    await callback.answer("ЗАГЛУШКА: queue leave (неделя 2)")


# ================= ================

# TODO (Владимир): реализовать все handlers недели 2 здесь.