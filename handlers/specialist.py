"""UI слотов Вовы: существующие операции сервиса Кирилла, без SQL."""
from datetime import datetime
import secrets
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
        await callback.message.answer(render("start_step"), reply_markup=keyboards.staff_back())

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
            await callback.message.answer(render("current_slot", row) + "\n\n" + render("start_step"), reply_markup=keyboards.staff_back())
        else:
            result = SlotService.delete(row["id"])
            await state.clear()
            await callback.message.answer(render(result.code, result.data))
            await show(callback, state)

    @router.message(specialist.slot_form, F.text)
    async def form(message, state):
        data = await state.get_data()
        # Любая правка, в том числе ошибочная, отменяет прежнее подтверждение.
        await state.update_data(pending_interval=None, save_token=None)
        if "\n" not in message.text and ";" not in message.text:
            try:
                value = datetime.strptime(message.text.strip(), "%Y-%m-%d %H:%M")
            except ValueError:
                await message.answer(render(Codes.INVALID) + "\n\n" + render("interval"), reply_markup=keyboards.staff_back())
                return
            if not data.get("draft_start"):
                await state.update_data(draft_start=value.strftime("%Y-%m-%d %H:%M"))
                await message.answer(render("end_step"), reply_markup=keyboards.staff_back())
                return
            start, end = interval(data["draft_start"] + ";" + message.text.strip())
            if start >= end:
                await message.answer(render(Codes.INVALID) + "\n" + render("end_step"))
                return
            token = secrets.token_hex(4)
            await state.update_data(pending_interval=[start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M")], save_token=token)
            await message.answer(render("slot_preview", {"start_at": start, "end_at": end}),
                                 reply_markup=keyboards._buttons([("Сохранить", f"staff:save:{token}"), ("Начать заново", "staff:restart")]))
            return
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

    @router.callback_query(specialist.slot_form, F.data.startswith("staff:save:"))
    async def save(callback, state):
        await callback.answer()
        data = await state.get_data()
        if callback.data != f"staff:save:{data.get('save_token')}" or not data.get("pending_interval"):
            await callback.message.answer(render(Codes.INVALID))
            return
        await form(callback.message.model_copy(update={"from_user": callback.from_user, "text": ";".join(data["pending_interval"])}), state)

    @router.callback_query(specialist.slot_form, F.data == "staff:restart")
    async def restart(callback, state):
        await callback.answer()
        data = await state.get_data()
        await state.set_data({key: data[key] for key in ("operation", "slot_id") if key in data})
        await callback.message.answer(render("start_step"), reply_markup=keyboards.staff_back())

    @router.message(specialist.slot_form)
    async def need_text(message):
        await message.answer(render("interval"), reply_markup=keyboards.staff_back())

    return router


def is_specialist(user_id):
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("role") == "specialist")
