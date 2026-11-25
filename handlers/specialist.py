"""UI слотов Вовы: существующие операции сервиса Кирилла, без SQL."""
from datetime import datetime
from zoneinfo import ZoneInfo
from aiogram import F, Router
from aiogram.types import CallbackQuery
from handlers.states import specialist
from handlers.staff_ports import StaffPorts
from messenger.keyboards import keyboards
from messenger.staff_view import render
from services.user_service import UserService
from services.slot_service import SlotService
from services.settings import settings
from services.results import Codes


def interval(text):
    parts = text.splitlines() if "\n" in text or "\r" in text else text.split(";")
    if len(parts) != 2:
        raise ValueError()
    return tuple(datetime.strptime(part.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(settings.TZ)) for part in parts)


def create_router(ports=None):
    ports = ports if ports is not None else StaffPorts()
    router = Router(name="specialist")
    router.message.filter(F.from_user.id.func(is_specialist))
    router.callback_query.filter(F.from_user.id.func(is_specialist))

    def identity(event):
        user = UserService.get_by_messenger_id(event.from_user.id)
        return user["id"], ports.specialist_id(user["id"])

    async def show(event, state):
        await state.clear()
        _, sid = identity(event)
        if sid is None:
            target = event.message if isinstance(event, CallbackQuery) else event
            await target.answer(render(Codes.FORBIDDEN))
            return
        rows = ports.list_slots(sid)
        target = event.message if isinstance(event, CallbackQuery) else event
        await target.answer(render("slots") + "\n" + ("\n".join(render("slot", r) for r in rows) or render("empty")),
                            reply_markup=keyboards.staff_slots(rows))

    @router.message(F.text == "Мои слоты")
    @router.callback_query(F.data == "staff:slots")
    async def slots(event, state):
        if isinstance(event, CallbackQuery):
            await event.answer()
        await show(event, state)

    @router.callback_query(F.data == "staff:create")
    async def create(callback, state):
        await callback.answer()
        if identity(callback)[1] is None:
            await state.clear()
            await callback.message.answer(render(Codes.FORBIDDEN))
            return
        if await state.get_state():
            await callback.message.answer(render("busy"))
            return
        await state.set_state(specialist.slot_form)
        await state.set_data({"operation": "create"})
        await callback.message.answer(render("interval"), reply_markup=keyboards.staff_back())

    @router.callback_query(F.data.regexp(r"^staff:(edit|delete):[0-9]+$"))
    async def action(callback, state):
        await callback.answer()
        _, operation, value = callback.data.split(":")
        _, sid = identity(callback)
        if sid is None:
            await state.clear()
            await callback.message.answer(render(Codes.FORBIDDEN))
            return
        row = next((r for r in ports.list_slots(sid) if r["id"] == int(value) and r["specialist_id"] == sid), None)
        if row is None:
            await callback.message.answer(render(Codes.FORBIDDEN))
            return
        if operation == "edit":
            if await state.get_state():
                await callback.message.answer(render("busy"))
                return
            await state.set_state(specialist.slot_form)
            await state.set_data({"operation": "edit", "slot_id": row["id"]})
            await callback.message.answer(render("interval"), reply_markup=keyboards.staff_back())
        else:
            result = SlotService.delete(row["id"])
            await state.clear()
            await callback.message.answer(render(result.code, result.data))
            await show(callback, state)

    @router.message(specialist.slot_form, F.text)
    async def form(message, state):
        try:
            start, end = interval(message.text)
        except ValueError:
            await message.answer(render(Codes.INVALID) + "\n\n" + render("interval"),
                                 reply_markup=keyboards.staff_back())
            return
        data = await state.get_data()
        actor, sid = identity(message)
        if sid is None:
            await state.clear()
            await message.answer(render(Codes.FORBIDDEN))
            return
        if data["operation"] == "create":
            result = SlotService.create(sid, start, end, created_by=actor)
        else:
            row = next((r for r in ports.list_slots(sid) if r["id"] == data["slot_id"] and r["specialist_id"] == sid), None)
            if row is None:
                await state.clear()
                await message.answer(render(Codes.FORBIDDEN))
                return
            result = SlotService.edit(row["id"], start, end)
        await state.clear()
        await message.answer(render(result.code, result.data))
        await show(message, state)

    @router.message(specialist.slot_form)
    async def need_text(message):
        await message.answer(render("interval"), reply_markup=keyboards.staff_back())

    return router


def is_specialist(user_id):
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("role") == "specialist")
