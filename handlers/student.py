"""Сценарии Вовы. Только сервисы; SQL и репозитории здесь запрещены."""
import logging
import secrets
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
from services.results import Codes, Result

logger = logging.getLogger(__name__)

# Меню не должно попадать в ответы опроса или в комментарий к записи.
LIST_MENU_TEXTS = {"Мои записи", "Очередь"}


def uid(event):
    return int(UserService.get_by_messenger_id(event.from_user.id)["id"])


def booking_text(row, result_data=None):
    data = {**row, **(result_data or {})}
    if "date" not in data:
        data["date"] = local_date(data.get("start_at"))
    data.setdefault("specialist", str(data.get("specialist_id", "")))
    return render(Codes.BOOKED, data)


async def refresh(event, adapter, text, keyboard):
    """Заменить старый список; при неудаче редактирования отправить новый."""
    message = event.message if isinstance(event, CallbackQuery) else None
    if message and await adapter.edit_message(message.chat.id, message.message_id, text, keyboard):
        return
    await reply(event, text, keyboard)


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
        result = ports.set_notified(booking_id, student_id, bool(delivered))
        if isinstance(result, Result) and result.code != Codes.OK:
            logger.error("notified update refused: booking=%s code=%s", booking_id, result.code)
    except NotImplementedError:
        logger.warning("notified API not connected: booking=%s", booking_id)
    except Exception:
        # Сбой сохранения флага не должен прерывать показ остальных записей.
        logger.exception("notified update failed: booking=%s", booking_id)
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


def ordered_slots(rows):
    """Ближайшие первыми; id стабилизирует страницы при одинаковом времени."""
    def key(row):
        date = datetime.fromisoformat(str(row["start_at"]).replace("Z", "+00:00"))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.timestamp(), int(row["id"])
    return sorted(rows, key=key)


def free_slots(filters):
    # Репозиторий по умолчанию возвращает 10 строк. Получаем все страницы
    # через публичный сервис, иначе page:2 никогда не появится в реальной БД.
    rows = []
    while True:
        batch = SlotService.list_free(**filters, limit=100, offset=len(rows))
        rows.extend(batch)
        if len(batch) < 100:
            return rows


def create_router(ports=None):
    ports = ports if ports is not None else StudentPorts()
    router = Router(name="student")

    async def slots(event, state, page=1):
        data = await state.get_data()
        rows = ordered_slots(free_slots(query_filters(data)))
        pages = max(1, (len(rows) + 9) // 10)
        if page < 1 or page > pages:
            await reply(event, render(Codes.INVALID))
            return
        await state.update_data(visible_slots=[r["id"] for r in rows[(page-1)*10:page*10]], queue_slots=[])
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

    async def show_filters(event, state):
        data = await state.get_data()
        try:
            # Сервис Кирилла может пока зависеть от заглушки репозитория Ивана.
            rows = free_slots(query_filters({}))
        except NotImplementedError:
            rows = []
        await reply(event, render("filters"), keyboards.filters_keyboard(
            data.get("specialist", "all"), data.get("time", "all"), specialists=rows))

    async def show_question(event, state):
        data = await state.get_data()
        question = data.get("question")
        if not question:
            await reply(event, render("test"), keyboards.skip_test_keyboard())
            return
        await reply(event, render("question", question), keyboards.test_question_keyboard(
            question["options"], data["question_token"]))

    async def apply_test_result(event, state, result):
        data = result.data or {}
        if result.code == Codes.RECOMMENDATION:
            recommendation = data.get("recommendation", "all")
            if recommendation not in {"mentor", "psychologist", "all"}:
                recommendation = "all"
            await state.set_data({"type": recommendation})
            await state.set_state(student.filters)
            await reply(event, render(Codes.RECOMMENDATION, {"recommendation": recommendation}))
            await show_filters(event, state)
        elif result.code == Codes.OK:
            question = data.get("question")
            previous = await state.get_data()
            test_id = data.get("test_id", previous.get("test_id"))
            if (not isinstance(question, dict) or not isinstance(question.get("options"), list)
                    or not question["options"] or not all(isinstance(option, str) and option for option in question["options"])
                    or not question.get("text") or "id" not in question or test_id is None):
                await state.clear()
                await reply(event, render(Codes.INVALID))
                return
            # Токен привязывает кнопку к текущему вопросу, старый тап не отвечает за следующий.
            await state.set_data({"test_id": test_id,
                                  "question": question, "question_token": secrets.token_hex(4)})
            await show_question(event, state)
        else:
            await state.clear()
            await reply(event, render(result.code, result.data))

    @router.message(F.text == "Записаться")
    @router.callback_query(F.data.in_({"menu:book", "action:start_test"}))
    async def book(event, state):
        await acknowledge(event)
        if await state.get_state():
            await reply(event, render("busy"))
            return
        await state.clear()
        await state.set_state(student.test)
        try:
            # ЗАГЛУШКА зависимости Кирилла: настоящий TestService пишет владелец.
            result = ports.start_test(uid(event))
        except NotImplementedError:
            await show_question(event, state)
            return
        await apply_test_result(event, state, result)

    @router.callback_query(student.test, F.data == "action:skip_test")
    async def skip(callback, state):
        await acknowledge(callback)
        data = await state.get_data()
        skip_test = getattr(ports, "skip_test", None)
        if skip_test and data.get("test_id") is not None:
            result = skip_test(uid(callback), data["test_id"])
            if result.code not in {Codes.OK, Codes.TEST_SKIPPED}:
                await reply(callback, render(result.code, result.data))
                return
        await state.set_data({})
        await state.set_state(student.filters)
        await reply(callback, render(Codes.TEST_SKIPPED))
        await show_filters(callback, state)

    @router.callback_query(student.test, F.data.regexp(r"^test:answer:[0-9a-f]{8}:[0-9]+$"))
    async def test_answer(callback, state):
        await acknowledge(callback)
        _, _, token, index = callback.data.split(":")
        data = await state.get_data()
        question = data.get("question", {})
        if token != data.get("question_token") or int(index) >= len(question.get("options", [])):
            await reply(callback, render(Codes.INVALID))
            return
        try:
            result = ports.answer_test(uid(callback), data["test_id"], question["id"], int(index))
        except NotImplementedError:
            await reply(callback, render("unavailable"), keyboards.skip_test_keyboard())
            return
        await apply_test_result(callback, state, result)

    @router.callback_query(F.data.startswith("test:answer:"))
    async def stale_test_answer(callback):
        await acknowledge(callback)
        await reply(callback, render(Codes.INVALID))

    @router.message(student.test, ~F.text.in_(LIST_MENU_TEXTS))
    async def repeat_question(message, state):
        await show_question(message, state)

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
        await show_filters(callback, state)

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
        rows = free_slots(query_filters(await state.get_data()))
        row = next((r for r in rows if r["id"] == slot_id), None)
        if row is None:
            await reply(callback, render(Codes.SLOT_TAKEN))
            return
        await state.update_data(slot_id=slot_id, selected=row, queue_slots=[])
        await state.set_state(student.comment)
        await reply(callback, render("comment"), keyboards.comment_keyboard())

    @router.message(student.comment, F.text, ~F.text.in_(LIST_MENU_TEXTS))
    @router.callback_query(student.comment, F.data == "comment:skip")
    async def finish(event, state, adapter):
        await acknowledge(event)
        data = await state.get_data()
        comment = None if isinstance(event, CallbackQuery) else event.text
        result = BookingService.book(uid(event), data["slot_id"], comment)
        await state.clear()
        text = (booking_text(data.get("selected", {}), result.data) if result.code == Codes.BOOKED
                else render(result.code, result.data))
        if result.code == Codes.BOOKED:
            await notify(adapter, ports, event.from_user.id, uid(event), result.data["booking_id"], text)
        else:
            await reply(event, text)

    @router.message(student.comment, ~F.text.in_(LIST_MENU_TEXTS))
    async def comment_requires_text(message):
        await reply(message, render("comment"), keyboards.comment_keyboard())

    @router.message(student.filters, ~F.text.in_(LIST_MENU_TEXTS))
    async def repeat_filters(message, state):
        await show_filters(message, state)

    async def show_bookings(event, state, adapter, *, resend=False, edit=False):
        await state.clear()
        try:
            rows = ports.list_bookings(uid(event))
        except NotImplementedError:
            await reply(event, render("unavailable"))
            return
        if resend:
            for row in rows:
                if not row.get("notified", True) and row.get("status") in {"booked", "confirmed"}:
                    if BookingService.resend_if_not_notified(row["id"], uid(event)):
                        await notify(adapter, ports, event.from_user.id, uid(event), row["id"], booking_text(row))
        display = [dict(row, date=local_date(row.get("start_at"))) for row in rows]
        text = render("bookings") + "\n" + ("\n".join(render("row", r) for r in rows) or render("empty"))
        keyboard = keyboards.my_bookings_keyboard(display)
        if edit:
            await refresh(event, adapter, text, keyboard)
        else:
            await reply(event, text, keyboard)

    @router.message(F.text == "Мои записи")
    @router.callback_query(F.data == "menu:my_bookings")
    async def bookings(event, state, adapter):
        await acknowledge(event)
        await show_bookings(event, state, adapter, resend=True)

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
            await show_bookings(callback, state, adapter, edit=True)
            return
        active = row.get("status") in {"booked", "confirmed"}
        if action == "cancel":
            if row.get("status") == "cancelled":
                result = Result(Codes.OK)  # Повторная отмена: уже достигнуто нужное состояние.
            elif not active:
                result = Result(Codes.CLOSED)
            else:
                result = BookingService.cancel(uid(callback), row["id"])
        elif active:
            result = Result(Codes.DUPLICATE)
        else:
            result = BookingService.book(uid(callback), row["slot_id"])
        await state.clear()
        if result.code == Codes.BOOKED:
            await notify(adapter, ports, callback.from_user.id, uid(callback), result.data["booking_id"],
                         booking_text(row, result.data))
        else:
            await reply(callback, render(result.code, result.data))
        await show_bookings(callback, state, adapter, edit=True)

    async def show_queue(event, state, adapter, *, edit=False):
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
        text = render("queue") + "\n" + ("\n".join(
            render("row", r) + " · " + str(r["position"]) for r in display) or render("empty"))
        keyboard = keyboards.queue_entries_keyboard(display)
        if edit:
            await refresh(event, adapter, text, keyboard)
        else:
            await reply(event, text, keyboard)

    @router.message(F.text == "Очередь")
    @router.callback_query(F.data == "menu:queue")
    async def queue(event, state, adapter):
        await acknowledge(event)
        await show_queue(event, state, adapter)

    @router.callback_query(F.data.regexp(r"^queue:(join|leave):[0-9]+$"))
    async def queue_action(callback, state, adapter):
        await acknowledge(callback)
        _, action, value = callback.data.split(":")
        slot_id = int(value)
        if action == "join" and (await state.get_state() != student.filters.state or
                                 slot_id not in (await state.get_data()).get("queue_slots", [])):
            await reply(callback, render(Codes.INVALID))
            return
        result = (WaitlistService.join(slot_id, uid(callback)) if action == "join"
                  else WaitlistService.leave(slot_id, uid(callback)))
        await state.clear()
        await reply(callback, render(result.code, result.data))
        await show_queue(callback, state, adapter, edit=True)

    return router
