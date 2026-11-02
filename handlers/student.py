"""Каркас недели 1. Бизнес-сценарии недели 2 Вовы пока заглушки."""
from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from handlers.states import student
from messenger.keyboards import keyboards


def create_router():
    router = Router(name="student")

    @router.message(F.text == "Записаться")
    @router.callback_query(F.data.in_({"menu:book", "action:start_test"}))
    async def book(event, state):
        if await state.get_state():
            if isinstance(event, CallbackQuery):
                await event.answer("Сценарий уже открыт")
            return
        await state.set_state(student.test)
        target = event.message if isinstance(event, CallbackQuery) else event
        if isinstance(event, CallbackQuery):
            await event.answer()
        await target.answer("ЗАГЛУШКА недели 2: тест. Можно пропустить.",
                            reply_markup=keyboards.skip_test_keyboard())

    @router.callback_query(student.test, F.data == "action:skip_test")
    async def skip(callback: CallbackQuery, state):
        await state.set_state(student.filters)
        await callback.answer()
        await callback.message.answer("Фильтры", reply_markup=keyboards.filters_keyboard())

    @router.message(F.text.in_({"Мои записи", "Очередь"}))
    @router.callback_query(F.data.in_({"menu:my_bookings", "menu:queue"}))
    async def list_stub(event, state):
        await state.clear()
        if isinstance(event, CallbackQuery):
            await event.answer("ЗАГЛУШКА недели 2: список")
        else:
            await event.answer("ЗАГЛУШКА недели 2: список")

    @router.callback_query(student.filters, F.data.startswith("filter:"))
    async def filters(callback: CallbackQuery, state):
        parts = callback.data.split(":")
        if parts == ["filter", "reset"]:
            await state.set_data({})
        elif len(parts) == 3 and parts[1] in {"type", "specialist", "time"}:
            await state.update_data({parts[1]: parts[2]})
        elif parts == ["filter", "apply"]:
            await state.clear()
            await callback.answer("ЗАГЛУШКА недели 2: SlotService.list_free (Васко)")
            return
        await callback.answer()

    @router.callback_query(F.data.regexp(r"^(slot:select|page|booking:cancel|booking:retry):[0-9]+$"))
    @router.callback_query(F.data == "queue:leave")
    async def action_stub(callback: CallbackQuery, state):
        # Реальные операции и проверка статуса появятся на неделе 2.
        await state.clear()
        await callback.answer("ЗАГЛУШКА недели 2: действие не выполняется")

    return router
