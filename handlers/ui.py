"""Общие UI-приёмы Вовы: страницы и жизненный цикл кнопок, без бизнес-логики."""
import logging
from datetime import datetime, timezone

from aiogram.types import CallbackQuery, Message
from messenger.keyboards import keyboards
from messenger.student_view import render

logger = logging.getLogger(__name__)
PAGE_SIZE = 5


def time_key(row):
    value = row.get("start_at")
    if not value:
        return 0, int(row.get("id", 0))
    value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp(), int(row.get("id", 0))


def paginate(rows, page=1):
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    # После удаления/выхода последняя страница может исчезнуть.
    page = min(max(1, page), pages)
    return rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], page, pages


async def remove_buttons(event, reference=None):
    if not getattr(event.bot.session, "supports_message_markup_edit", True):
        return  # ЗАГЛУШКА транспорта: корпоративный API не возвращает реальные ID сообщений.
    if reference is None:
        message = event.message if isinstance(event, CallbackQuery) else None
        if not message:
            return
        reference = {"chat_id": message.chat.id, "message_id": message.message_id}
    try:
        await event.bot.edit_message_reply_markup(**reference, reply_markup=None)
    except Exception:
        # Удалённое сообщение/сбой сети не должны мешать операции. Токены всё равно проверяются.
        logger.info("Unable to remove old UI buttons")


async def retire_prompt(event, state):
    data = await state.get_data()
    reference = data.pop("ui_prompt", None)
    if reference:
        await state.set_data(data)
        await remove_buttons(event, reference)
    if isinstance(event, CallbackQuery) and event.message:
        current = {"chat_id": event.message.chat.id, "message_id": event.message.message_id}
        if current != reference:
            await remove_buttons(event, current)


async def prompt(event, state, text, keyboard):
    supports_edit = getattr(event.bot.session, "supports_message_markup_edit", True)
    if isinstance(event, CallbackQuery) and event.message:
        data = await state.get_data()
        reference = data.pop("ui_prompt", None)
        current = {"chat_id": event.message.chat.id, "message_id": event.message.message_id}
        if reference and reference != current:
            await state.set_data(data)
            await remove_buttons(event, reference)
        try:
            sent = await event.message.edit_text(text, reply_markup=keyboard)
            target_msg = sent if isinstance(sent, Message) else event.message
            if supports_edit:
                await state.update_data(ui_prompt={"chat_id": target_msg.chat.id, "message_id": target_msg.message_id})
            return
        except Exception:
            await remove_buttons(event, current)
            sent = await event.message.answer(text, reply_markup=keyboard)
            if isinstance(sent, Message) and supports_edit:
                await state.update_data(ui_prompt={"chat_id": sent.chat.id, "message_id": sent.message_id})
            return
    await retire_prompt(event, state)
    sent = await event.answer(text, reply_markup=keyboard)
    if isinstance(sent, Message) and supports_edit:
        await state.update_data(ui_prompt={"chat_id": sent.chat.id, "message_id": sent.message_id})


async def stale_notice(callback):
    """Не сбрасывает текущую форму из-за чужой старой кнопки."""
    # Запоздавший callback может относиться к уже обновлённому сообщению:
    # не снимаем с него актуальные кнопки и не трогаем FSM.
    value = callback.data or ""
    if value.startswith("staff:"):
        action = ("Открыть мои слоты", "staff:slots")
    elif value.startswith("admin:"):
        action = ("Открыть меню", "menu:back")
    elif value.startswith("queue:"):
        action = ("Открыть очередь", "menu:queue")
    else:
        action = ("Открыть мои записи", "menu:my_bookings")
    if callback.message:
        await callback.message.answer(render("stale"), reply_markup=keyboards._buttons([action]))
