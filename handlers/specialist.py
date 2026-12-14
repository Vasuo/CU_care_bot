"""UI слотов Вовы: существующие операции сервиса Кирилла, без SQL."""
from datetime import datetime, timedelta
import secrets
from zoneinfo import ZoneInfo
from aiogram import F, Router
from aiogram.types import CallbackQuery
from handlers.states import specialist
from handlers.staff_ports import StaffPorts
from handlers.ui import paginate, time_key, prompt, retire_prompt, stale_notice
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

    async def show(event, state, page=1):
        await retire_prompt(event, state)
        await state.clear()
        _, sid = identity(event)
        if sid is None:
            target = event.message if isinstance(event, CallbackQuery) else event
            await target.answer(render(Codes.FORBIDDEN))
            return
        rows = ports.list_slots(sid)
        now = datetime.now(ZoneInfo(settings.TZ)).timestamp()
        # Ближайшие будущие первыми, прошедшие — после них, от новых к старым.
        rows.sort(key=lambda r: (time_key(r)[0] <= now, time_key(r)[0] if time_key(r)[0] > now else -time_key(r)[0], r["id"]))
        rows, page, pages = paginate(rows, page)
        target = event.message if isinstance(event, CallbackQuery) else event
        text = render("slots") + "\n" + render("page", {"page": page, "pages": pages}) + "\n" + ("\n".join(render("slot", r) for r in rows) or render("empty"))
        keyboard = keyboards.staff_slots(rows, page, pages)
        if isinstance(event, CallbackQuery):
            try:
                await target.edit_text(text, reply_markup=keyboard)
                return
            except Exception:
                pass  # Если старое сообщение нельзя изменить, показываем новый список.
        await target.answer(text, reply_markup=keyboard)

    async def start_prompt(event, state, error=None, *, prefix=None):
        token = secrets.token_hex(4)
        today = datetime.now(ZoneInfo(settings.TZ)).date()
        dates = [(today + timedelta(days=offset)).isoformat() for offset in range(7)]
        await state.update_data(date_token=token, quick_dates=dates)
        buttons = [(render("date_button", {"date": value, "offset": offset}), f"staff:date:{token}:{value}") for offset, value in enumerate(dates)]
        parts = [part for part in (render(error) if error else None, prefix, render("start_step")) if part]
        await prompt(event, state, "\n\n".join(parts), keyboards._buttons(buttons))

    async def end_prompt(event, state, error=None):
        token = secrets.token_hex(4)
        await state.update_data(duration_token=token)
        buttons = [(f"{minutes} мин", f"staff:duration:{token}:{minutes}") for minutes in (30, 45, 60)]
        buttons.append(("Начать заново", "staff:restart"))
        await prompt(event, state, (render(error) + "\n\n" if error else "") + render("end_step"), keyboards._buttons(buttons))

    @router.message(F.text == "Мои слоты")
    @router.callback_query(F.data == "staff:slots")
    async def slots(event, state):
        if isinstance(event, CallbackQuery):
            await event.answer()
        await show(event, state)

    @router.callback_query(F.data.regexp(r"^staff:page:[0-9]+$"))
    async def slots_page(callback, state):
        await callback.answer()
        if await state.get_state():
            await stale_notice(callback)
            return
        await show(callback, state, int(callback.data.split(":")[-1]))

    @router.callback_query(F.data == "staff:create")
    async def create(callback, state):
        await callback.answer()
        if identity(callback)[1] is None:
            await state.clear()
            await callback.message.answer(render(Codes.FORBIDDEN))
            return
        if await state.get_state():
            await callback.message.answer(render("busy"), reply_markup=keyboards._buttons([("Мои слоты", "staff:slots")]))
            return
        await state.set_state(specialist.slot_form)
        await state.set_data({"operation": "create"})
        await start_prompt(callback, state)

    @router.callback_query(F.data.regexp(r"^staff:(edit|delete|close):[0-9]+$"))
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
        if await state.get_state():
            await callback.message.answer(render("busy"), reply_markup=keyboards._buttons([("Мои слоты", "staff:slots")]))
            return
        if operation == "edit":
            await state.set_state(specialist.slot_form)
            await state.set_data({"operation": "edit", "slot_id": row["id"]})
            await start_prompt(callback, state, prefix=render("current_slot", row))
        elif operation == "close":
            if row["status"] != "booked":
                await callback.message.answer(render(Codes.INVALID))
                return
            token = secrets.token_hex(4)
            await state.set_state(specialist.delete_confirm)
            await state.set_data({"pending_close": {"id": row["id"], "token": token}})
            await prompt(callback, state, render("close_prompt", row), keyboards._buttons([
                ("Да, закрыть слот", f"staff:close_yes:{row['id']}:{token}"), ("Оставить", "staff:slots")]))
        else:
            if row["status"] != "free":
                await callback.message.answer(render(Codes.SLOT_BUSY))
                return
            token = secrets.token_hex(4)
            await state.set_state(specialist.delete_confirm)
            await state.set_data({"pending_delete": {"id": row["id"], "token": token,
                                  "start_at": str(row["start_at"]), "end_at": str(row["end_at"])}})
            await prompt(callback, state, render("delete_prompt", row), keyboards._buttons([
                ("Удалить", f"staff:delete_yes:{row['id']}:{token}"), ("Оставить", "staff:slots")]))

    @router.callback_query(specialist.delete_confirm, F.data.regexp(r"^staff:close_yes:[0-9]+:[0-9a-f]{8}$"))
    async def close_yes(callback, state, adapter):
        await callback.answer()
        _, _, value, token = callback.data.split(":")
        pending = (await state.get_data()).get("pending_close", {})
        if pending.get("id") != int(value) or pending.get("token") != token:
            await stale_notice(callback)
            return
        _, sid = identity(callback)
        row = next((r for r in ports.list_slots(sid) if r["id"] == int(value) and r["specialist_id"] == sid), None) if sid is not None else None
        await retire_prompt(callback, state)
        await state.clear()
        if row is None:
            await callback.message.answer(render(Codes.FORBIDDEN))
        else:
            async def _notify_student(student_id: int, text: str) -> None:
                user = UserService.get_by_id(student_id)
                if user and user.get("messenger_id") is not None:
                    await adapter.send_message(int(user["messenger_id"]), text)
            result = await SlotService.close(row["id"], notify=_notify_student)
            await callback.message.answer(render(result.code, result.data))
        await show(callback, state)

    @router.callback_query(specialist.delete_confirm, F.data.regexp(r"^staff:delete_yes:[0-9]+:[0-9a-f]{8}$"))
    async def delete_yes(callback, state):
        await callback.answer()
        _, _, value, token = callback.data.split(":")
        pending = (await state.get_data()).get("pending_delete", {})
        if pending.get("id") != int(value) or pending.get("token") != token:
            await stale_notice(callback)
            return
        _, sid = identity(callback)
        row = next((r for r in ports.list_slots(sid) if r["id"] == int(value) and r["specialist_id"] == sid), None) if sid is not None else None
        await retire_prompt(callback, state)
        await state.clear()
        if row is None:
            await callback.message.answer(render(Codes.FORBIDDEN))
        elif any(str(row[key]) != pending[key] for key in ("start_at", "end_at")):
            await callback.message.answer(render("delete_changed"))
        else:
            result = SlotService.delete(row["id"])
            await callback.message.answer(render(result.code, result.data))
        await show(callback, state)

    @router.message(specialist.delete_confirm)
    async def delete_needs_button(message):
        await message.answer(render("delete_use_buttons"), reply_markup=keyboards._buttons([("Оставить слот", "staff:slots")]))

    @router.callback_query(specialist.slot_form, F.data.regexp(r"^staff:date:[0-9a-f]{8}:[0-9-]+$"))
    async def quick_date(callback, state):
        await callback.answer()
        _, _, token, value = callback.data.split(":")
        data = await state.get_data()
        if token != data.get("date_token") or value not in data.get("quick_dates", []) or data.get("draft_start"):
            await stale_notice(callback)
            return
        await state.update_data(selected_date=value, date_token=None)
        await prompt(callback, state, render("start_time", {"date": value}), keyboards._buttons([("Выбрать другую дату", "staff:restart")]))

    @router.callback_query(specialist.slot_form, F.data.regexp(r"^staff:duration:[0-9a-f]{8}:(30|45|60)$"))
    async def quick_duration(callback, state):
        await callback.answer()
        _, _, token, minutes = callback.data.split(":")
        data = await state.get_data()
        if token != data.get("duration_token") or not data.get("draft_start") or data.get("pending_interval"):
            await stale_notice(callback)
            return
        end = datetime.strptime(data["draft_start"], "%Y-%m-%d %H:%M") + timedelta(minutes=int(minutes))
        await form(callback.message.model_copy(update={"from_user": callback.from_user, "text": end.strftime("%Y-%m-%d %H:%M")}), state)

    @router.message(specialist.slot_form, F.text)
    async def form(message, state):
        data = await state.get_data()
        # Любая правка, в том числе ошибочная, отменяет прежнее подтверждение.
        await retire_prompt(message, state)
        await state.update_data(pending_interval=None, save_token=None, duration_token=None, date_token=None)
        if "\n" not in message.text and ";" not in message.text:
            try:
                raw = message.text.strip()
                if not data.get("draft_start") and data.get("selected_date") and len(raw) == 5:
                    raw = data["selected_date"] + " " + raw
                value = datetime.strptime(raw, "%Y-%m-%d %H:%M")
            except ValueError:
                if data.get("draft_start"):
                    await end_prompt(message, state, "datetime_error")
                elif data.get("selected_date"):
                    await prompt(message, state, render("time_error") + "\n" + render("start_time", {"date": data["selected_date"]}), keyboards._buttons([("Выбрать другую дату", "staff:restart")]))
                else:
                    await start_prompt(message, state, "datetime_error")
                return
            if not data.get("draft_start"):
                await state.update_data(draft_start=value.strftime("%Y-%m-%d %H:%M"))
                await end_prompt(message, state)
                return
            start, end = interval(data["draft_start"] + ";" + value.strftime("%Y-%m-%d %H:%M"))
            if start >= end:
                await end_prompt(message, state, "end_error")
                return
            if start <= datetime.now(ZoneInfo(settings.TZ)):
                await state.update_data(draft_start=None, selected_date=None)
                await start_prompt(message, state, "past_error")
                return
            token = secrets.token_hex(4)
            await state.update_data(pending_interval=[start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M")], save_token=token)
            await prompt(message, state, render("slot_preview", {"start_at": start, "end_at": end}),
                         keyboards._buttons([("Сохранить", f"staff:save:{token}"), ("Начать заново", "staff:restart")]))
            return
        try:
            start, end = interval(message.text)
        except ValueError:
            await message.answer(render("datetime_error") + "\n\n" + render("interval"),
                                 reply_markup=keyboards.staff_back())
            return
        if start >= end:
            await message.answer(render("end_error"), reply_markup=keyboards.staff_back())
            return
        if start <= datetime.now(ZoneInfo(settings.TZ)):
            await message.answer(render("past_error"), reply_markup=keyboards.staff_back())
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
            await stale_notice(callback)
            return
        await retire_prompt(callback, state)
        await form(callback.message.model_copy(update={"from_user": callback.from_user, "text": ";".join(data["pending_interval"])}), state)

    @router.callback_query(specialist.slot_form, F.data == "staff:restart")
    async def restart(callback, state):
        await callback.answer()
        data = await state.get_data()
        await retire_prompt(callback, state)
        await state.set_data({key: data[key] for key in ("operation", "slot_id") if key in data})
        await start_prompt(callback, state)

    @router.message(specialist.slot_form)
    async def need_text(message):
        await message.answer(render("interval"), reply_markup=keyboards.staff_back())

    return router


def is_specialist(user_id):
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("role") == "specialist")
