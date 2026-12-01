"""Мост Вовы: NormalizedUpdate -> существующий Dispatcher без Telegram HTTP.

Не меняет HTTP API адаптера Льва. Доставка файлов и ожидание корпоративного
подтверждения зависят от отсутствующих возможностей его контракта.
"""
import asyncio
import itertools
import logging
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage, EditMessageText, AnswerCallbackQuery, GetMe
from aiogram.types import Message, Chat, User, Update, CallbackQuery

logger = logging.getLogger(__name__)


def message(user_id, message_id, text=None):
    return Message(message_id=message_id, date=datetime.now(timezone.utc),
                   chat=Chat(id=user_id, type="private"),
                   from_user=User(id=user_id, is_bot=False, first_name=str(user_id)), text=text)


def normalize_for_dispatcher(event, sequence):
    if type(event.user_id) is not int or event.user_id <= 0:
        raise ValueError("Invalid corporate user_id")
    msg = message(event.user_id, event.message_id or sequence, event.text)
    if event.callback_data is not None:
        return Update(update_id=sequence, callback_query=CallbackQuery(
            id=str(sequence), from_user=msg.from_user, chat_instance="corporate",
            data=event.callback_data, message=msg))
    if event.text is not None:
        return Update(update_id=sequence, message=msg)
    raise ValueError("Unsupported corporate update")


class CorporateSession(BaseSession):
    supports_message_markup_edit = False  # ЗАГЛУШКА Льва: нет API снятия кнопок и реальных ID отправленных сообщений.
    def __init__(self, adapter):
        super().__init__()
        self.adapter = adapter
        self.sequence = itertools.count(1)

    async def close(self):
        pass  # HTTP-сессией владеет CorporateAdapter, закрывается в main.

    async def stream_content(self, *args, **kwargs):
        raise NotImplementedError("Corporate file download API not available")
        yield b""  # интерфейс BaseSession требует async generator

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return User(id=bot.id, is_bot=True, first_name="Corporate", username="corporate_bot", active_usernames=[])
        if isinstance(method, AnswerCallbackQuery):
            return True  # локальное подтверждение Dispatcher, Telegram не вызывается
        if isinstance(method, (SendMessage, EditMessageText)):
            keyboard = method.reply_markup
            if keyboard is not None:
                keyboard = keyboard.model_dump(mode="json", exclude_unset=True)
            if isinstance(method, SendMessage):
                success = await self.adapter.send_message(method.chat_id, method.text, keyboard)
            else:
                success = await self.adapter.edit_message(method.chat_id, method.message_id, method.text, keyboard)
            if not success:
                raise OSError("Corporate message delivery failed")
            # Только локальный результат Telegram-shaped вызова; реальный ID
            # исходящего сообщения HTTP-контракт адаптера пока не возвращает.
            return message(method.chat_id, getattr(method, "message_id", None) or next(self.sequence), method.text)
        raise NotImplementedError("Corporate transport method is not available")


async def run_corporate(dp, adapter, *, stop=None, poll_interval=1):
    # Служебный id для FSM/Dispatcher. Ни этот токен, ни Bot не обращаются в Telegram.
    bot = Bot("999999:corporate-local-transport", session=CorporateSession(adapter))
    stop = stop or asyncio.Event()
    try:
        await dp.emit_startup(bot=bot)
        logger.info("corporate adapter started")
        for sequence in itertools.count(1):
            if stop.is_set():
                break
            try:
                event = await adapter.get_update()
                if event is not None:
                    await dp.feed_update(bot, normalize_for_dispatcher(event, sequence))
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Corporate update failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_interval)
            except TimeoutError:
                pass
    finally:
        await dp.emit_shutdown(bot=bot)
        await bot.session.close()
