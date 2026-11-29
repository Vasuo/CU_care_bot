"""Админский UI Вовы: массовое создание, получение файла, /admins."""
import io
import logging
from datetime import date, time, timedelta
from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.filters import Command
from core.slots import BulkTemplate
from handlers.states import admin
from handlers.staff_ports import StaffPorts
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


def bulk_template(text, actor_id):
    parts = [p.strip() for p in (text.splitlines() if "\n" in text or "\r" in text else text.split(";"))]
    if len(parts) != 7:
        raise ValueError()
    sid, first, last, start, end, duration, weekdays = parts
    first, last = date.fromisoformat(first), date.fromisoformat(last)
    days = tuple(sorted(set(int(d.strip()) - 1 for d in weekdays.split(","))))
    # Ограничиваем размер пользовательского ввода, генерация и пересечения — сервис Кирилла.
    if int(sid) <= 0 or not 0 < int(duration) <= 1440 or not 0 <= (last-first).days <= 366 or any(d not in range(7) for d in days):
        raise ValueError()
    start, end = time.fromisoformat(start), time.fromisoformat(end)
    if start.tzinfo or end.tzinfo or start >= end:
        raise ValueError()
    return BulkTemplate(int(sid), first, last, start, end, int(duration), days, created_by=actor_id)


def create_router(ports=None):
    ports = ports if ports is not None else StaffPorts()
    router = Router(name="admin")
    router.message.filter(F.from_user.id.func(is_admin))
    router.callback_query.filter(F.from_user.id.func(is_admin))

    @router.message(Command("admins", ignore_mention=True))
    @router.callback_query(F.data == "admin:users")
    async def admins(event, state):
        await state.clear()
        if isinstance(event, CallbackQuery):
            await event.answer()
        actor = UserService.get_by_messenger_id(event.from_user.id)["id"]
        rows = ports.list_admins(actor)
        target = event.message if isinstance(event, CallbackQuery) else event
        await target.answer(render("admins") + "\n" + ("\n".join(render("admin_row", r) for r in rows) or render("empty")))

    @router.callback_query(F.data.in_({"admin:upload", "admin:create_slots"}))
    async def begin(callback, state):
        await callback.answer()
        await state.clear()
        upload = callback.data == "admin:upload"
        await state.set_state(admin.upload if upload else admin.bulk_create)
        await callback.message.answer(render("upload" if upload else "bulk"), reply_markup=keyboards.staff_back())

    @router.message(admin.upload, F.document)
    async def document(message, state, adapter):
        document = message.document
        if document.file_size and document.file_size > MAX_UPLOAD:
            await message.answer(render(Codes.INVALID))
            return
        await state.clear()  # Повторная доставка документа не выполняет импорт второй раз.
        try:
            with UploadBuffer() as buffer:
                await adapter.bot.download(document.file_id, destination=buffer)
                actor = UserService.get_by_messenger_id(message.from_user.id)["id"]
                # ЗАГЛУШКА владельца импорта: не выбираем формат и не разбираем файл за него.
                result = ports.import_lists(actor, document.file_name, buffer.getvalue())
            await message.answer(render(result.code, result.data))
        except NotImplementedError:
            await message.answer(render("unavailable"))
        except Exception:
            logger.exception("upload failed")
            await message.answer(render(Codes.UPLOAD_FAILED))

    @router.message(admin.upload)
    async def wait_file(message):
        await message.answer(render("upload"))

    @router.message(admin.bulk_create, F.text)
    async def bulk(message, state):
        actor = UserService.get_by_messenger_id(message.from_user.id)["id"]
        try:
            template = bulk_template(message.text, actor)
        except (ValueError, OverflowError):
            await message.answer(render(Codes.INVALID) + "\n\n" + render("bulk"),
                                 reply_markup=keyboards.staff_back())
            return
        await state.clear()
        results = SlotService.bulk_create(template)
        created = sum(r.code == Codes.OK for r in results)
        await message.answer(render("bulk_result", {"created": created, "total": len(results)}))
        for result in results:
            if result.code != Codes.OK:
                # CONFLICT пока отсутствует в render Васко: не вводим свой бизнес-код/текст.
                await message.answer(render(result.code, result.data))

    @router.message(admin.bulk_create)
    async def bulk_text(message):
        await message.answer(render("bulk"))

    @router.callback_query(F.data == "admin:reports")
    async def reports(callback, state):
        await state.clear()
        await callback.answer()
        if getattr(ports, "report_service", None) is None:
            await callback.message.answer(render("unavailable"))
            return
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Посещаемость", callback_data="admin:report:attendance")],
            [InlineKeyboardButton(text="Загрузка слотов", callback_data="admin:report:slot_load")],
            [InlineKeyboardButton(text="Длина очереди", callback_data="admin:report:queue_length")],
            [InlineKeyboardButton(text="Отмены", callback_data="admin:report:cancellations")],
            [InlineKeyboardButton(text="Назад", callback_data="admin:menu")],
        ])
        await callback.message.answer("Выберите отчёт:", reply_markup=markup)

    @router.callback_query(F.data.startswith("admin:report:"))
    async def choose_report(callback, state):
        await callback.answer()
        report_type = callback.data.rsplit(":", 1)[-1]
        if report_type not in {"attendance", "slot_load", "queue_length", "cancellations"}:
            await callback.message.answer(render(Codes.INVALID))
            return
        await state.update_data(report_type=report_type)
        await state.set_state(admin.report_period)
        await callback.message.answer(
            "Введите период в формате YYYY-MM-DD;YYYY-MM-DD. "
            "Или отправьте «30» для отчёта за последние 30 дней."
        )

    @router.message(admin.report_period, F.text)
    async def report_period(message, state):
        if getattr(ports, "report_service", None) is None:
            await state.clear()
            await message.answer(render("unavailable"))
            return
        raw = (message.text or "").strip()
        try:
            if raw == "30":
                end = date.today()
                start = end - timedelta(days=29)
            else:
                parts = [part.strip() for part in raw.split(";")]
                if len(parts) != 2:
                    raise ValueError
                start, end = date.fromisoformat(parts[0]), date.fromisoformat(parts[1])
                if start > end:
                    raise ValueError
            data = await state.get_data()
            report_type = data["report_type"]
            report = getattr(ports.report_service, report_type)(
                start.isoformat(), end.isoformat()
            )
            await state.clear()
            await message.answer(report.summary)
            if report.csv_path:
                await message.answer_document(FSInputFile(report.csv_path))
        except (ValueError, KeyError):
            await message.answer(
                "Некорректный период. Укажите две даты YYYY-MM-DD через ; "
                "или отправьте 30."
            )
        except Exception:
            logger.exception("report generation failed")
            await state.clear()
            await message.answer("Не удалось сформировать отчёт. Проверьте журнал приложения и повторите попытку.")

    return router


def is_admin(user_id):
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("role") == "admin")
