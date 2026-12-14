"""Сценарии Вовы. Только сервисы; SQL и репозитории здесь запрещены."""
import logging
import secrets
from datetime import datetime, timezone
from calendar import monthrange
from aiogram import F, Router
from aiogram.types import CallbackQuery
from handlers.states import student
from handlers.student_ports import StudentPorts
from handlers.ui import paginate, time_key, prompt, retire_prompt, stale_notice
from messenger.keyboards import keyboards
from messenger.student_view import render, local_date
from services.booking_service import BookingService
from services.slot_service import SlotService
from services.waitlist_service import WaitlistService
from services.user_service import UserService
from services.results import Codes, Result

logger = logging.getLogger(__name__)

# Меню не должно попадать в ответы опроса или в комментарий к записи.
LIST_MENU_TEXTS = {"Записаться", "Мои записи", "Очередь"}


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


async def screen(event, text, keyboard):
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, reply_markup=keyboard)
            return
        except Exception:
            logger.info("screen edit failed; sending a new screen")
    await reply(event, text, keyboard)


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
    # Запись к наставнику отключена в v1: без явного типа ищем только психолога.
    filters.setdefault("specialist_type", "psychologist")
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


def past_slot(row):
    value = row.get("start_at")
    if value is None:
        return False  # Отсутствующие данные проверяет сервис, не подменяем его контракт.
    start = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start <= datetime.now(timezone.utc)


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

    async def slots(event, state, page=1, queue_page=1):
        data = await state.get_data()
        rows = ordered_slots(free_slots(query_filters(data)))
        pages = max(1, (len(rows) + 9) // 10)
        if page < 1 or page > pages:
            await reply(event, render(Codes.INVALID))
            return
        await state.update_data(visible_slots=[r["id"] for r in rows[(page-1)*10:page*10]], queue_slots=[])
        if not rows:
            try:
                candidates = ports.queue_candidates(query_filters(data))
            except NotImplementedError:
                await reply(event, render("no_slots") + "\n" + render("unavailable"),
                            keyboards.no_slots_keyboard())
                return
            if not candidates:
                await reply(event, render("no_slots_or_queue"), keyboards.no_slots_keyboard())
                return
            candidates, queue_page, queue_pages = paginate(sorted(candidates, key=time_key), queue_page)
            await state.update_data(queue_slots=[r["id"] for r in candidates])
            await reply(event, render(Codes.NO_SLOTS))
            await screen(event, render("queue") + "\n" + render("page", {"page": queue_page, "pages": queue_pages}),
                         keyboards.queue_join_keyboard(candidates, queue_page, queue_pages))
            return
        display = [dict(r, date=local_date(r.get("start_at")), time="") for r in rows[(page-1)*10:page*10]]
        await screen(event, render("slots_page", {"page": page, "pages": pages}), keyboards.slots_page_keyboard(display, page, pages))

    async def show_filters(event, state):
        data = await state.get_data()
        try:
            # Сервис Кирилла может пока зависеть от заглушки репозитория Ивана.
            rows = free_slots(query_filters({"type": data.get("type", "all")}))
        except NotImplementedError:
            rows = []
        # Старые кнопки другого типа не должны создавать несовместимый фильтр.
        await state.update_data(filter_specialists=sorted({
            str(r["specialist_id"]) for r in rows if r.get("specialist_id") is not None
        }))
        await screen(event, render("filters"), keyboards.filters_keyboard(
            data.get("specialist", "all"), data.get("time", "all"), specialists=rows, type_filter=data.get("type", "all")))

    async def show_question(event, state):
        data = await state.get_data()
        question = data.get("question")
        if not question:
            await prompt(event, state, render("test"), keyboards.skip_test_keyboard())
            return
        await prompt(event, state, render("question", question), keyboards.test_question_keyboard(
            question["options"], data["question_token"]))

    async def apply_test_result(event, state, result):
        await retire_prompt(event, state)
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
            await reply(event, render("busy"), keyboards.staff_back())
            return
        await retire_prompt(event, state)
        await state.clear()
        await state.set_state(student.test)
        try:
            # Тест-опрос отменён заказчиком; TestService не реализуется.
            # Путь сохранён как точка расширения: порт поднимет NotImplementedError,
            # UI сразу показывает «Пропустить» и фильтры.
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
        await retire_prompt(callback, state)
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
        await stale_notice(callback)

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
        elif parts == ["filter", "back"]:
            await state.update_data(visible_slots=[], queue_slots=[])
        elif len(parts) == 3 and (
            # Запись к наставнику отключена в v1: кнопки mentor/all убраны (см. keyboards).
            (parts[1] == "type" and parts[2] in {"psychologist"}) or
            (parts[1] == "time" and parts[2] in {"all", "next_month"}) or
            (parts[1] == "specialist" and (parts[2] == "all" or parts[2].isdigit()))):
            if parts[1] == "specialist" and parts[2] != "all":
                if parts[2] not in (await state.get_data()).get("filter_specialists", []):
                    await stale_notice(callback)
                    await show_filters(callback, state)
                    return
            await state.update_data({parts[1]: parts[2]}, visible_slots=[], queue_slots=[])
            if parts[1] == "type":
                await state.update_data(specialist="all")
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
            await stale_notice(callback)
            return
        rows = free_slots(query_filters(await state.get_data()))
        row = next((r for r in rows if r["id"] == slot_id), None)
        if row is None:
            await reply(callback, render(Codes.SLOT_TAKEN))
            await slots(callback, state)
            return
        token = secrets.token_hex(4)
        await state.update_data(slot_id=slot_id, selected=row, queue_slots=[], booking_token=token)
        await state.set_state(student.comment)
        await prompt(callback, state, render("selected_slot", row), keyboards.comment_keyboard(token))

    @router.message(student.comment, F.text, ~F.text.in_(LIST_MENU_TEXTS))
    @router.callback_query(student.comment, F.data.startswith("comment:skip"))
    async def finish(event, state, adapter):
        await acknowledge(event)
        data = await state.get_data()
        if isinstance(event, CallbackQuery) and event.data != f"comment:skip:{data.get('booking_token')}":
            await stale_notice(event)
            return
        comment = None if isinstance(event, CallbackQuery) else event.text
        changed = False
        if past_slot(data.get("selected", {})):
            result = Result(Codes.CLOSED)
        else:
            current = next((row for row in free_slots(query_filters(data)) if row["id"] == data["slot_id"]), None)
            if current is None:
                result = Result(Codes.SLOT_TAKEN)
            elif any(current.get(key) != data.get("selected", {}).get(key) for key in ("start_at", "end_at")):
                changed = True
                result = Result(Codes.INVALID)
            else:
                result = BookingService.book(uid(event), data["slot_id"], comment)
        await retire_prompt(event, state)
        await state.clear()
        text = (booking_text(data.get("selected", {}), result.data) if result.code == Codes.BOOKED
                else render("slot_changed") if changed else render(result.code, result.data))
        if result.code == Codes.BOOKED:
            await notify(adapter, ports, event.from_user.id, uid(event), result.data["booking_id"], text)
            await reply(event, render("booking_next"), keyboards._buttons([("Мои записи", "menu:my_bookings")]))
        else:
            await reply(event, text)
            if changed or result.code in {Codes.SLOT_TAKEN, Codes.SLOT_BUSY}:
                await state.set_state(student.filters)
                await state.set_data({key: data[key] for key in ("type", "specialist", "time") if key in data})
                await slots(event, state)

    @router.callback_query(student.comment, F.data == "comment:back")
    async def comment_back(callback, state):
        await acknowledge(callback)
        data = await state.get_data()
        await retire_prompt(callback, state)
        await state.set_data({key: data[key] for key in ("type", "specialist", "time") if key in data})
        await state.set_state(student.filters)
        await slots(callback, state)

    @router.message(student.comment, ~F.text.in_(LIST_MENU_TEXTS))
    async def comment_requires_text(message, state):
        data = await state.get_data()
        await prompt(message, state, render("selected_slot", data.get("selected", {})), keyboards.comment_keyboard(data.get("booking_token")))

    @router.message(student.filters, ~F.text.in_(LIST_MENU_TEXTS))
    async def repeat_filters(message, state):
        await show_filters(message, state)

    async def show_bookings(event, state, adapter, *, resend=False, edit=False, history=False, page=1):
        await retire_prompt(event, state)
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
        rows = [row for row in rows if (row.get("status") not in {"booked", "confirmed"} or past_slot(row)) == history]
        rows, page, pages = paginate(sorted(rows, key=time_key, reverse=history), page)
        display = [dict(row, date=local_date(row.get("start_at"))) for row in rows]
        text = render("history" if history else "bookings") + "\n" + render("page", {"page": page, "pages": pages}) + "\n\n" + ("\n\n".join(render("row", r) for r in rows) or render("history_empty" if history else "bookings_empty"))
        keyboard = keyboards.my_bookings_keyboard(display, history=history, page=page, pages=pages)
        if edit:
            await refresh(event, adapter, text, keyboard)
        else:
            await reply(event, text, keyboard)

    @router.message(F.text == "Мои записи")
    @router.callback_query(F.data == "menu:my_bookings")
    async def bookings(event, state, adapter):
        await acknowledge(event)
        await show_bookings(event, state, adapter, resend=True, edit=isinstance(event, CallbackQuery))

    @router.callback_query(F.data == "booking:history")
    async def history(callback, state, adapter):
        await acknowledge(callback)
        await show_bookings(callback, state, adapter, history=True, edit=True)

    @router.callback_query(F.data.regexp(r"^booking:list:(upcoming|history):[0-9]+$"))
    async def bookings_page(callback, state, adapter):
        await acknowledge(callback)
        if await state.get_state():
            await stale_notice(callback)
            return
        _, _, view, page = callback.data.split(":")
        await show_bookings(callback, state, adapter, history=view == "history", page=int(page), edit=True)

    @router.callback_query(F.data.regexp(r"^booking:new:[0-9]+$"))
    async def new_time(callback, state):
        await acknowledge(callback)
        if await state.get_state():
            await stale_notice(callback)
            return
        rows = ports.list_bookings(uid(callback))
        row = next((r for r in rows if r["id"] == int(callback.data.split(":")[-1])), None)
        if row is None:
            await reply(callback, render(Codes.NOT_FOUND))
            return
        await retire_prompt(callback, state)
        await state.set_state(student.filters)
        stype = row.get("specialist_type", "psychologist")
        await state.set_data({"type": "psychologist" if stype in {"mentor", "all", None, ""} else stype})
        await show_filters(callback, state)

    @router.callback_query(F.data.regexp(r"^booking:cancel_yes:[0-9]+:[0-9a-f]{8}$"))
    async def cancel_yes(callback, state, adapter):
        _, _, value, token = callback.data.split(":")
        pending = (await state.get_data()).get("pending_cancel")
        if pending != {"id": int(value), "token": token}:
            await acknowledge(callback)
            await stale_notice(callback)
            return
        await retire_prompt(callback, state)
        await state.clear()
        await booking_action(callback.model_copy(update={"data": f"booking:cancel:{value}"}), state, adapter, confirmed=True)

    @router.callback_query(F.data.regexp(r"^booking:(cancel|retry):[0-9]+$"))
    async def booking_action(callback, state, adapter, confirmed=False):
        await acknowledge(callback)
        if await state.get_state():
            await stale_notice(callback)
            return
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
        if action == "cancel" and active and not confirmed:
            token = secrets.token_hex(4)
            await retire_prompt(callback, state)
            await state.clear()
            await state.set_data({"pending_cancel": {"id": row["id"], "token": token}})
            await prompt(callback, state, render("cancel_prompt") + "\n\n" + render("row", row),
                         keyboards._buttons([("Да, отменить", f"booking:cancel_yes:{row['id']}:{token}"),
                                             ("Сохранить запись", "menu:my_bookings")]))
            return
        if action == "cancel":
            if row.get("status") == "cancelled":
                result = Result(Codes.OK)  # Повторная отмена: уже достигнуто нужное состояние.
            elif not active:
                result = Result(Codes.CLOSED)
            else:
                result = BookingService.cancel(uid(callback), row["id"])
        elif active:
            result = Result(Codes.DUPLICATE)
        elif past_slot(row):
            result = Result(Codes.CLOSED)
        else:
            result = BookingService.book(uid(callback), row["slot_id"])
        await retire_prompt(callback, state)
        await state.clear()
        if result.code == Codes.BOOKED:
            await notify(adapter, ports, callback.from_user.id, uid(callback), result.data["booking_id"],
                         booking_text(row, result.data))
        else:
            await reply(callback, render(result.code, result.data))
        await show_bookings(callback, state, adapter, edit=True)

    async def show_queue(event, state, adapter, *, edit=False, page=1):
        await retire_prompt(event, state)
        await state.clear()
        try:
            rows = ports.list_queue(uid(event))
        except NotImplementedError:
            await reply(event, render("unavailable"))
            return
        rows, page, pages = paginate(sorted(rows, key=time_key), page)
        display = []
        for row in rows:
            position = WaitlistService.my_position(row["slot_id"], uid(event))
            display.append(dict(row, position=position))
        text = render("queue") + "\n" + render("page", {"page": page, "pages": pages}) + "\n\n" + ("\n\n".join(render("queue_row", r) for r in display) or render("queue_empty"))
        keyboard = keyboards.queue_entries_keyboard(display, page, pages)
        if edit:
            await refresh(event, adapter, text, keyboard)
        else:
            await reply(event, text, keyboard)

    @router.message(F.text == "Очередь")
    @router.callback_query(F.data == "menu:queue")
    async def queue(event, state, adapter):
        await acknowledge(event)
        await show_queue(event, state, adapter, edit=isinstance(event, CallbackQuery))

    @router.callback_query(F.data.regexp(r"^queue:list:[0-9]+$"))
    async def queue_page(callback, state, adapter):
        await acknowledge(callback)
        if await state.get_state():
            await stale_notice(callback)
            return
        await show_queue(callback, state, adapter, edit=True, page=int(callback.data.split(":")[-1]))

    @router.callback_query(student.filters, F.data.regexp(r"^queue:choices:[0-9]+$"))
    async def queue_choices(callback, state):
        await acknowledge(callback)
        await slots(callback, state, queue_page=int(callback.data.split(":")[-1]))

    @router.callback_query(F.data.regexp(r"^queue:accept:[0-9]+$"))
    async def queue_accept(callback, state, adapter):
        await acknowledge(callback)
        if await state.get_state():
            await stale_notice(callback)
            return
        slot_id = int(callback.data.split(":")[-1])
        student_id = uid(callback)
        try:
            rows = ports.list_queue(student_id)
        except NotImplementedError:
            await reply(callback, render("unavailable"))
            return
        entry = next((r for r in rows if int(r["slot_id"]) == slot_id and r.get("status") == "offered"), None)
        if entry is None:
            await stale_notice(callback)
            return
        result = BookingService.book(student_id, slot_id)
        await retire_prompt(callback, state)
        await state.clear()
        if result.code == Codes.BOOKED:
            WaitlistService.accept(int(entry["id"]))
            await notify(adapter, ports, callback.from_user.id, student_id, result.data["booking_id"],
                         booking_text(entry, result.data))
        else:
            await reply(callback, render(result.code, result.data))
        await show_queue(callback, state, adapter, edit=True)

    @router.callback_query(F.data.regexp(r"^queue:(join|leave):[0-9]+$"))
    async def queue_action(callback, state, adapter):
        await acknowledge(callback)
        _, action, value = callback.data.split(":")
        slot_id = int(value)
        if action == "leave" and await state.get_state():
            await stale_notice(callback)
            return
        if action == "join" and (await state.get_state() != student.filters.state or
                                 slot_id not in (await state.get_data()).get("queue_slots", [])):
            await stale_notice(callback)
            return
        result = (WaitlistService.join(slot_id, uid(callback)) if action == "join"
                  else WaitlistService.leave(slot_id, uid(callback)))
        await retire_prompt(callback, state)
        await state.clear()
        await reply(callback, render(result.code, result.data))
        await show_queue(callback, state, adapter, edit=True)

    return router
