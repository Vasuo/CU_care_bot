"""Сценарии Вовы. Только сервисы; SQL и репозитории здесь запрещены."""
import logging
from datetime import datetime, timezone
from calendar import monthrange
from aiogram import F, Router
from aiogram.types import CallbackQuery
from handlers.states import student
from handlers.student_ports import StudentPorts
from messenger.keyboards import keyboards
from messenger.student_view import render, local_date
from services.booking_service import BookingService
from services.slot_service import SlotService
from services.waitlist_service import WaitlistService
from services.user_service import UserService
from services.results import Codes

logger = logging.getLogger(__name__)


def uid(event):
    return int(UserService.get_by_messenger_id(event.from_user.id)["id"])


async def reply(event, text, keyboard=None):
    target = event.message if isinstance(event, CallbackQuery) else event
    if target:
        await target.answer(text, reply_markup=keyboard)


async def acknowledge(event):
    if isinstance(event, CallbackQuery):
        await event.answer()


async def notify(adapter, ports, messenger_id, student_id, booking_id, text):
    try:
        delivered = await adapter.send_message(messenger_id, text)
    except Exception:
        logger.exception("booking delivery failed: booking=%s", booking_id)
        delivered = False
    # Никогда не отмечаем доставленным сообщение с неуспешной отправкой.
    try:
        ports.set_notified(booking_id, student_id, bool(delivered))
    except NotImplementedError:
        logger.warning("notified API not connected: booking=%s", booking_id)
    return delivered


def query_filters(data):
    filters = {}
    if data.get("type", "all") != "all":
        filters["specialist_type"] = data["type"]
    if data.get("specialist", "all") != "all":
        filters["specialist_id"] = int(data["specialist"])
    now = datetime.now(timezone.utc)
    filters["from_at"] = now.isoformat()
    if data.get("time") == "next_month":
        year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
        filters["to_at"] = now.replace(year=year, month=month,
            day=min(now.day, monthrange(year, month)[1])).isoformat()
    return filters


def create_router(ports=None):
    ports = ports if ports is not None else StudentPorts()
    router = Router(name="student")

    async def slots(event, state, page=1):
        data = await state.get_data()
        rows = SlotService.list_free(**query_filters(data))
        pages = max(1, (len(rows) + 9) // 10)
        if page < 1 or page > pages:
            await reply(event, render(Codes.INVALID))
            return
        await state.update_data(visible_slots=[r["id"] for r in rows[(page-1)*10:page*10]])
        if not rows:
            await reply(event, render(Codes.NO_SLOTS))
            try:
                candidates = ports.queue_candidates(query_filters(data))
            except NotImplementedError:
                await reply(event, render("unavailable"))
                return
            await state.update_data(queue_slots=[r["id"] for r in candidates])
            await reply(event, render("queue"), keyboards.queue_join_keyboard(candidates))
            return
        display = [dict(r, date=local_date(r.get("start_at")), time="") for r in rows[(page-1)*10:page*10]]
        await reply(event, render("slots"), keyboards.slots_page_keyboard(display, page, pages))

    @router.message(F.text == "Записаться")
    @router.callback_query(F.data.in_({"menu:book", "action:start_test"}))
    async def book(event, state):
        await acknowledge(event)
        if await state.get_state():
            await reply(event, render("busy"))
            return
        await state.set_state(student.test)
        await reply(event, render("test"), keyboards.skip_test_keyboard())

    @router.callback_query(student.test, F.data == "action:skip_test")
    async def skip(callback, state):
        await acknowledge(callback)
        await state.set_state(student.filters)
        await reply(callback, render(Codes.TEST_SKIPPED))
        await reply(callback, render("filters"), keyboards.filters_keyboard())

    @router.callback_query(student.filters, F.data.startswith("filter:"))
    async def filters(callback, state):
        await acknowledge(callback)
        parts = callback.data.split(":")
        if parts == ["filter", "apply"]:
            await slots(callback, state)
            return
        if parts == ["filter", "reset"]:
            await state.set_data({})
        elif len(parts) == 3 and (
            (parts[1] == "type" and parts[2] in {"all", "mentor", "psychologist"}) or
            (parts[1] == "time" and parts[2] in {"all", "next_month"}) or
            (parts[1] == "specialist" and (parts[2] == "all" or parts[2].isdigit()))):
            await state.update_data({parts[1]: parts[2]}, visible_slots=[], queue_slots=[])
        else:
            await reply(callback, render(Codes.INVALID))
            return
        data = await state.get_data()
        rows = SlotService.list_free(**query_filters({}))
        await reply(callback, render("filters"), keyboards.filters_keyboard(
            data.get("specialist", "all"), data.get("time", "all"), specialists=rows))

    @router.callback_query(student.filters, F.data.regexp(r"^page:[0-9]+$"))
    async def page(callback, state):
        await acknowledge(callback)
        await slots(callback, state, int(callback.data.split(":")[-1]))

    @router.callback_query(student.filters, F.data.regexp(r"^slot:select:[0-9]+$"))
    async def select(callback, state):
        await acknowledge(callback)
        slot_id = int(callback.data.split(":")[-1])
        if slot_id not in (await state.get_data()).get("visible_slots", []):
            await reply(callback, render(Codes.INVALID))
            return
        rows = SlotService.list_free(**query_filters(await state.get_data()))
        row = next((r for r in rows if r["id"] == slot_id), None)
        if row is None:
            await reply(callback, render(Codes.SLOT_TAKEN))
            return
        await state.update_data(slot_id=slot_id, selected=row)
        await state.set_state(student.comment)
        await reply(callback, render("comment"), keyboards.comment_keyboard())

    @router.message(student.comment, F.text)
    @router.callback_query(student.comment, F.data == "comment:skip")
    async def finish(event, state, adapter):
        await acknowledge(event)
        data = await state.get_data()
        comment = None if isinstance(event, CallbackQuery) else event.text
        result = BookingService.book(uid(event), data["slot_id"], comment)
        await state.clear()
        text = render(result.code, dict(data.get("selected", {}), **(result.data or {}),
            date=local_date(data.get("selected", {}).get("start_at")),
            specialist=data.get("selected", {}).get("specialist", "")))
        if result.code == Codes.BOOKED:
            await notify(adapter, ports, event.from_user.id, uid(event), result.data["booking_id"], text)
        else:
            await reply(event, text)

    @router.message(F.text == "Мои записи")
    @router.callback_query(F.data == "menu:my_bookings")
    async def bookings(event, state, adapter):
        await acknowledge(event)
        await state.clear()
        try:
            rows = ports.list_bookings(uid(event))
        except NotImplementedError:
            await reply(event, render("unavailable"))
            return
        for row in rows:
            if not row.get("notified", True) and BookingService.resend_if_not_notified(row["id"], uid(event)):
                await notify(adapter, ports, event.from_user.id, uid(event), row["id"],
                             render(Codes.BOOKED, dict(row, date=local_date(row.get("start_at")))))
        await state.update_data(bookings={str(r["id"]): r for r in rows})
        await reply(event, render("bookings") + "\n" + ("\n".join(render("row", r) for r in rows) or render("empty")),
                    keyboards.my_bookings_keyboard(rows))

    @router.callback_query(F.data.regexp(r"^booking:(cancel|retry):[0-9]+$"))
    async def booking_action(callback, state, adapter):
        await acknowledge(callback)
        _, action, value = callback.data.split(":")
        # Читаем актуальные данные через сервисный порт, не доверяем callback или кэшу.
        try:
            rows = ports.list_bookings(uid(callback))
        except NotImplementedError:
            await reply(callback, render("unavailable"))
            return
        row = next((r for r in rows if r["id"] == int(value)), None)
        if row is None:
            await reply(callback, render(Codes.NOT_FOUND))
            return
        result = (BookingService.cancel(uid(callback), row["id"]) if action == "cancel"
                  else BookingService.book(uid(callback), row["slot_id"]))
        await state.clear()
        if result.code == Codes.BOOKED:
            await notify(adapter, ports, callback.from_user.id, uid(callback), result.data["booking_id"],
                         render(result.code, dict(result.data or {}, date=local_date(row.get("start_at")), specialist=row.get("specialist", ""))))
        else:
            await reply(callback, render(result.code, result.data))

    @router.message(F.text == "Очередь")
    @router.callback_query(F.data == "menu:queue")
    async def queue(event, state):
        await acknowledge(event)
        await state.clear()
        try:
            rows = ports.list_queue(uid(event))
        except NotImplementedError:
            await reply(event, render("unavailable"))
            return
        display = []
        for row in rows:
            position = WaitlistService.my_position(row["slot_id"], uid(event))
            display.append(dict(row, position=position))
        await reply(event, render("queue") + "\n" + ("\n".join(
            render("row", r) + " · " + str(r["position"]) for r in display) or render("empty")),
            keyboards.queue_entries_keyboard(display))

    @router.callback_query(F.data.regexp(r"^queue:(join|leave):[0-9]+$"))
    async def queue_action(callback, state):
        await acknowledge(callback)
        _, action, value = callback.data.split(":")
        slot_id = int(value)
        if action == "join" and slot_id not in (await state.get_data()).get("queue_slots", []):
            await reply(callback, render(Codes.INVALID))
            return
        result = (WaitlistService.join(slot_id, uid(callback)) if action == "join"
                  else WaitlistService.leave(slot_id, uid(callback)))
        await state.clear()
        await reply(callback, render(result.code, result.data))

    return router
