"""Админский UI Вовы: массовое создание, получение файла, /admins."""
import io
import logging
import secrets
from datetime import date, time, timedelta
from aiogram import F, Router
from aiogram.types import CallbackQuery, FSInputFile, BufferedInputFile
from aiogram.filters import Command
from core.slots import BulkTemplate
from handlers.states import admin
from handlers.staff_ports import StaffPorts
from handlers.ui import prompt, retire_prompt, stale_notice
from messenger.keyboards import keyboards
from messenger.staff_view import render
from services.slot_service import SlotService
from services.user_service import UserService
from services.results import Codes

logger = logging.getLogger(__name__)
MAX_UPLOAD = 10 * 1024 * 1024


class UploadBuffer(io.BytesIO):
    def write(self, value):
        if self.tell() + len(value) > MAX_UPLOAD:
            raise ValueError("upload too large")
        return super().write(value)


class FormInputError(ValueError):
    """Ошибка формата UI; бизнес-отказы по-прежнему возвращает сервис через Result."""
    def __init__(self, hint):
        self.hint = hint
        super().__init__(hint)


def validate_bulk_field(fields, value):
    step = len(fields)
    hint = {0: "specialist_error", 1: "date_error", 2: "date_error", 3: "time_error",
            4: "time_error", 5: "duration_error", 6: "weekdays_error"}[step]
    try:
        if step == 0:
            if int(value) <= 0:
                raise ValueError()
        elif step in (1, 2):
            parsed = date.fromisoformat(value)
            if step == 2 and not 0 <= (parsed - date.fromisoformat(fields[1])).days <= 366:
                raise FormInputError("date_range_error")
        elif step in (3, 4):
            parsed = time.fromisoformat(value)
            if parsed.tzinfo is not None:
                raise ValueError()
            if step == 4 and parsed <= time.fromisoformat(fields[3]):
                raise FormInputError("end_error")
        elif step == 5:
            minutes = int(value)
            if not 0 < minutes <= 1440:
                raise ValueError()
            start_t = time.fromisoformat(fields[3])
            end_t = time.fromisoformat(fields[4])
            span_min = (end_t.hour * 60 + end_t.minute) - (start_t.hour * 60 + start_t.minute)
            if minutes > span_min:
                raise FormInputError("duration_interval_error")
        else:
            if not value:
                raise ValueError()
            selected = {int(day.strip()) - 1 for day in value.split(",")}
            if any(day not in range(7) for day in selected):
                raise ValueError()
            first = date.fromisoformat(fields[1])
            last = date.fromisoformat(fields[2])
            span = (last - first).days + 1
            available = {(first + timedelta(days=offset)).weekday() for offset in range(min(span, 7))}
            if not (selected & available):
                raise FormInputError("weekdays_range_error")
    except FormInputError:
        raise
    except ValueError as exc:
        raise FormInputError(hint) from exc


def bulk_template(text, actor_id):
    parts = [p.strip() for p in (text.splitlines() if "\n" in text or "\r" in text else text.split(";"))]
    if len(parts) != 7:
        raise FormInputError("bulk_format_error")
    for index, value in enumerate(parts):
        validate_bulk_field(parts[:index], value)
    sid, first, last, start, end, duration, weekdays = parts
    first, last = date.fromisoformat(first), date.fromisoformat(last)
    days = tuple(sorted(set(int(d.strip()) - 1 for d in weekdays.split(","))))
    # Формат/размер проверены выше. Генерация и пересечения — сервис Кирилла.
    start, end = time.fromisoformat(start), time.fromisoformat(end)
    return BulkTemplate(int(sid), first, last, start, end, int(duration), days, created_by=actor_id)


def _count_bulk_slots(template):
    count = 0
    days = set(template.weekdays)
    duration = timedelta(minutes=template.duration_minutes)
    current = template.date_start
    while current <= template.date_end:
        if current.weekday() in days:
            start_min = template.time_start.hour * 60 + template.time_start.minute
            end_min = template.time_end.hour * 60 + template.time_end.minute
            step = int(duration.total_seconds() // 60)
            if step > 0 and end_min >= start_min:
                count += (end_min - start_min) // step
        current += timedelta(days=1)
    return count


async def _enrich_csv_with_time_ids(adapter, content: bytes) -> bytes:
    """Дополнить CSV колонкой time_user_id, разрезолвив login через Time."""
    resolve = getattr(adapter, "resolve_username", None)
    if not callable(resolve):
        return content
    import csv
    import io
    from messenger.time_adapter import time_user_id_to_int
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "login" not in reader.fieldnames:
        return content
    rows = list(reader)
    fields = list(reader.fieldnames)
    if "time_user_id" not in fields:
        fields.append("time_user_id")
    for index, row in enumerate(rows, start=2):
        login = (row.get("login") or "").strip().lstrip("@")
        if not login or (row.get("time_user_id") or "").strip():
            continue
        try:
            time_id = await resolve(login)
        except Exception:
            logger.exception("resolve login failed: %s", login)
            time_id = None
        if not time_id:
            logger.warning("login не найден в Time: %s (строка %d)", login, index)
            continue
        row["time_user_id"] = str(time_id)
        if not (row.get("messenger_id") or "").strip():
            row["messenger_id"] = str(time_user_id_to_int(str(time_id)))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: (row.get(key) or "") for key in fields})
    return out.getvalue().encode("utf-8")


def create_router(ports=None):
    ports = ports if ports is not None else StaffPorts()
    router = Router(name="admin")
    router.message.filter(F.from_user.id.func(is_admin))
    router.callback_query.filter(F.from_user.id.func(is_admin))

    async def show_bulk_step(message, state, error=None):
        data = await state.get_data()
        fields = data["bulk_fields"]
        token = secrets.token_hex(4)
        await state.update_data(bulk_step_token=token)
        back = ("Назад", f"admin:bulk_back:{token}") if len(fields) > 1 else ("Выбрать специалиста", "admin:create_slots")
        if len(fields) == 7:
            await state.update_data(bulk_token=token)
            try:
                count = _count_bulk_slots(bulk_template("\n".join(fields), 0))
            except FormInputError:
                count = None
            await prompt(message, state, render("bulk_preview", {"fields": fields, "specialist": data["bulk_name"], "count": count}),
                                 keyboards._buttons([("Создать слоты", f"admin:bulk_save:{token}"), back,
                                                                  ("Начать заново", "admin:create_slots")]))
        else:
            buttons = []
            if len(fields) == 6:
                buttons = [("Будни", f"admin:bulk_days:{token}:weekdays"), ("Все дни", f"admin:bulk_days:{token}:all")]
            await prompt(message, state, (render(error) + "\n\n" if error else "") + render("bulk_step", {"step": len(fields)}),
                         keyboards._buttons(buttons + [back]))

    @router.message(Command("admins", ignore_mention=True))
    @router.callback_query(F.data == "admin:users")
    async def admins(event, state):
        await state.clear()
        actor = UserService.get_by_messenger_id(event.from_user.id)["id"]
        rows = ports.list_admins(actor)
        text = render("admins") + "\n" + ("\n".join(render("admin_row", r) for r in rows) or render("empty"))
        if isinstance(event, CallbackQuery):
            await event.answer()
            if event.message:
                try:
                    await event.message.edit_text(text, reply_markup=keyboards.staff_back())
                    return
                except Exception:
                    await retire_prompt(event, state)
                    await event.message.answer(text, reply_markup=keyboards.staff_back())
                    return
        await retire_prompt(event, state)
        await event.answer(text, reply_markup=keyboards.staff_back())

    @router.callback_query(F.data.in_({"admin:upload", "admin:create_slots"}))
    async def begin(callback, state):
        await callback.answer()
        await retire_prompt(callback, state)
        await state.clear()
        upload = callback.data == "admin:upload"
        await state.set_state(admin.upload if upload else admin.bulk_create)
        if upload:
            await prompt(callback, state, render("upload"), keyboards._buttons([("Скачать CSV-шаблон", "admin:template")]))
            return
        if callable(getattr(ports, "list_specialists", None)):
            rows = ports.list_specialists()
            if rows:
                await state.update_data(bulk_specialists={str(row["id"]): row["full_name"] for row in rows})
                await prompt(callback, state, render("choose_specialist"), keyboards._buttons([
                    (row["full_name"], f"admin:bulk_specialist:{row['id']}") for row in rows]))
                return
        await callback.message.answer(render("bulk"), reply_markup=keyboards.staff_back())

    @router.callback_query(admin.upload, F.data == "admin:template")
    async def template(callback):
        await callback.answer()
        await callback.message.answer_document(BufferedInputFile(
            b"\xef\xbb\xbffull_name,course,stream,role,messenger_id,login,specialist_type\n", filename="users_template.csv"))
        await callback.message.answer(render("template_hint"))

    @router.callback_query(admin.bulk_create, F.data.startswith("admin:bulk_specialist:"))
    async def bulk_specialist(callback, state):
        await callback.answer()
        sid = callback.data.split(":")[-1]
        rows = (await state.get_data()).get("bulk_specialists", {})
        if sid not in rows:
            await stale_notice(callback)
            return
        await retire_prompt(callback, state)
        await state.set_data({"bulk_fields": [sid], "bulk_name": rows[sid]})
        await show_bulk_step(callback.message, state)

    @router.callback_query(admin.bulk_create, F.data.startswith("admin:bulk_back:"))
    async def bulk_back(callback, state):
        await callback.answer()
        data = await state.get_data()
        fields = data.get("bulk_fields", [])
        if callback.data != f"admin:bulk_back:{data.get('bulk_step_token')}" or len(fields) <= 1:
            await stale_notice(callback)
            return
        # Удаляем исправляемое поле и старое подтверждение. Предыдущие ответы сохраняются.
        await state.update_data(bulk_fields=fields[:-1], bulk_token=None)
        await show_bulk_step(callback.message, state)

    @router.callback_query(admin.bulk_create, F.data.regexp(r"^admin:bulk_days:[0-9a-f]{8}:(weekdays|all)$"))
    async def bulk_days(callback, state):
        await callback.answer()
        _, _, token, choice = callback.data.split(":")
        data = await state.get_data()
        if token != data.get("bulk_step_token") or len(data.get("bulk_fields", [])) != 6:
            await stale_notice(callback)
            return
        value = "1,2,3,4,5" if choice == "weekdays" else "1,2,3,4,5,6,7"
        await bulk(callback.message.model_copy(update={"from_user": callback.from_user, "text": value}), state)

    @router.message(admin.upload, F.document)
    async def document(message, state, adapter):
        document = message.document
        if document.file_size and document.file_size > MAX_UPLOAD:
            await message.answer(render(Codes.INVALID))
            return
        await retire_prompt(message, state)
        await state.clear()  # Повторная доставка документа не выполняет импорт второй раз.
        try:
            with UploadBuffer() as buffer:
                # В корпоративном режиме файл забирает сам адаптер;
                # в Telegram-режиме остаётся путь через aiogram Bot.
                getter = getattr(adapter, "download_file", None)
                if callable(getter):
                    buffer.write(await getter(document.file_id))
                else:
                    await adapter.bot.download(document.file_id, destination=buffer)
                content = await _enrich_csv_with_time_ids(adapter, buffer.getvalue())
                actor = UserService.get_by_messenger_id(message.from_user.id)["id"]
                result = ports.import_lists(actor, document.file_name, content)
            await message.answer(render(result.code, result.data), reply_markup=keyboards.staff_back())
        except NotImplementedError:
            await message.answer(render("unavailable"), reply_markup=keyboards.staff_back())
        except Exception:
            logger.exception("upload failed")
            await message.answer(render(Codes.UPLOAD_FAILED), reply_markup=keyboards.staff_back())

    @router.message(admin.upload)
    async def wait_file(message):
        await message.answer(render("upload"))

    @router.message(admin.bulk_create, F.text)
    async def bulk(message, state):
        actor = UserService.get_by_messenger_id(message.from_user.id)["id"]
        data = await state.get_data()
        fields = data.get("bulk_fields")
        if fields and len(message.text.splitlines()) < 7 and len(message.text.split(";")) < 7:
            if len(fields) >= 7:
                await show_bulk_step(message, state)
                return
            value = message.text.strip()
            try:
                validate_bulk_field(fields, value)
                updated = fields + [value]
                if len(updated) == 7:
                    bulk_template("\n".join(updated), actor)
            except FormInputError as exc:
                await show_bulk_step(message, state, exc.hint)
                return
            await state.update_data(bulk_fields=updated)
            await show_bulk_step(message, state)
            return
        try:
            template = bulk_template(message.text, actor)
        except FormInputError as exc:
            await message.answer(render(exc.hint) + "\n\n" + render("bulk"),
                                 reply_markup=keyboards.staff_back())
            return
        await retire_prompt(message, state)
        await state.clear()
        results = SlotService.bulk_create(template)
        created = sum(r.code == Codes.OK for r in results)
        errors = {}
        for result in results:
            if result.code != Codes.OK:
                errors[result.code] = (errors.get(result.code, (0, result))[0] + 1, result)
        await message.answer(render("bulk_result", {"created": created, "total": len(results)}),
                             reply_markup=None if errors else keyboards.staff_back())
        if errors:
            await message.answer(
                "\n".join(render("bulk_error", {"count": count, "reason": render(result.code, result.data)})
                          for count, result in errors.values()),
                reply_markup=keyboards.staff_back(),
            )

    @router.callback_query(admin.bulk_create, F.data.startswith("admin:bulk_save:"))
    async def bulk_save(callback, state):
        await callback.answer()
        data = await state.get_data()
        if callback.data != f"admin:bulk_save:{data.get('bulk_token')}" or len(data.get("bulk_fields", [])) != 7:
            await stale_notice(callback)
            return
        await retire_prompt(callback, state)
        await bulk(callback.message.model_copy(update={"from_user": callback.from_user, "text": "\n".join(data["bulk_fields"])}), state)

    @router.message(admin.bulk_create)
    async def bulk_text(message, state):
        if (await state.get_data()).get("bulk_fields"):
            await show_bulk_step(message, state)
            return
        await message.answer(render("bulk"), reply_markup=keyboards.staff_back())

    @router.callback_query(F.data == "admin:reports")
    async def reports(callback, state):
        await retire_prompt(callback, state)
        await state.clear()
        await callback.answer()
        await state.set_state(admin.report_period)
        await prompt(callback, state, render("report_prompt"), keyboards.report_types())

    @router.callback_query(admin.report_period, F.data.startswith("admin:report:"))
    async def choose_report(callback, state):
        await callback.answer()
        kind = callback.data.split(":")[-1]
        if kind not in {"attendance", "slot_load", "queue_length", "cancellations"}:
            await callback.message.answer(render(Codes.INVALID))
            return
        await state.set_data({"report_kind": kind})
        await prompt(callback, state, render("report_period"), keyboards._buttons([
            ("Ближайшие 7 дней", "admin:period:next:7"), ("Ближайшие 30 дней", "admin:period:next:30"),
            ("Последние 7 дней", "admin:period:7"), ("Последние 30 дней", "admin:period:30"),
            ("Назад к отчётам", "admin:reports")]))

    @router.callback_query(admin.report_period, F.data.in_({"admin:period:7", "admin:period:30", "admin:period:next:7", "admin:period:next:30"}))
    async def period(callback, state):
        await callback.answer()
        parts = callback.data.split(":")
        days = int(parts[-1]) - 1
        today = date.today()
        if parts[2] == "next":
            start, end = today, today + timedelta(days=days)
        else:
            start, end = today - timedelta(days=days), today
        await report_input(callback.message.model_copy(update={"from_user": callback.from_user, "text": f"{start} {end}"}), state)

    @router.message(admin.report_period, F.text)
    async def report_input(message, state):
        raw = message.text.strip()
        # Сохраняем добавленные командой варианты периода: две даты через ;
        # либо последние 30 дней. Остальной UI работает через порт.
        if raw == "30":
            end = date.today()
            raw = f"{end - timedelta(days=29)} {end}"
        parts = raw.replace(";", " ").split()
        kind = (await state.get_data()).get("report_kind")
        if kind and len(parts) == 2:
            parts.insert(0, kind)
        if len(parts) != 3 or parts[0] not in {"attendance", "slot_load", "queue_length", "cancellations"}:
            await message.answer(render("report_format_error"))
            return
        try:
            start, end = date.fromisoformat(parts[1]), date.fromisoformat(parts[2])
        except ValueError:
            await message.answer(render("date_error"))
            return
        if start > end:
            await message.answer(render("report_range_error"))
            return
        actor = UserService.get_by_messenger_id(message.from_user.id)["id"]
        try:
            result = ports.build_report(actor, parts[0], start, end)
        except NotImplementedError:
            await message.answer(render("unavailable"))
            return
        await retire_prompt(message, state)
        await state.clear()
        if result.code != Codes.OK:
            await message.answer(render(result.code, result.data))
            return
        await message.answer(result.data["summary"],
                             reply_markup=None if result.data.get("csv_path") else keyboards.staff_back())
        if result.data.get("csv_path"):
            await message.answer_document(FSInputFile(result.data["csv_path"]), reply_markup=keyboards.staff_back())

    @router.message(admin.report_period)
    async def report_needs_text(message):
        await message.answer(render("report_prompt"), reply_markup=keyboards.report_types())

    return router


def is_admin(user_id):
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("role") == "admin")
