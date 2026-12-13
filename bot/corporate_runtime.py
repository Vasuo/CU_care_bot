"""Мост Вовы: NormalizedUpdate -> существующий Dispatcher без Telegram HTTP.

HTTP-шлюз Льва/Вовы поддерживает polling/webhook и ожидание подтверждений.
Доставка файлов остаётся неподдерживаемой возможностью контракта.
"""
import asyncio
import itertools
import logging
import os
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    SendMessage,
    SendDocument,
    EditMessageText,
    EditMessageReplyMarkup,
    AnswerCallbackQuery,
    GetMe,
)
from aiogram.types import Message, Chat, User, Update, CallbackQuery, Document

logger = logging.getLogger(__name__)


def message(user_id, message_id, text=None):
    return Message(message_id=message_id, date=datetime.now(timezone.utc),
                   chat=Chat(id=user_id, type="private"),
                   from_user=User(id=user_id, is_bot=False, first_name=str(user_id)), text=text)


def normalize_for_dispatcher(event, sequence):
    if type(event.user_id) is not int or event.user_id <= 0:
        raise ValueError("Invalid corporate user_id")
    msg = message(event.user_id, event.message_id or sequence, event.text)
    if event.document is not None:
        file_key = str(event.document_id or f"doc-{sequence}")
        msg = msg.model_copy(update={"document": Document(
            file_id=file_key, file_unique_id=file_key,
            file_name=event.document_name or "upload.csv",
            file_size=len(event.document), mime_type="text/csv")})
    if event.callback_data is not None:
        return Update(update_id=sequence, callback_query=CallbackQuery(
            id=str(sequence), from_user=msg.from_user, chat_instance="corporate",
            data=event.callback_data, message=msg))
    if event.text is not None or event.document is not None:
        return Update(update_id=sequence, message=msg)
    raise ValueError("Unsupported corporate update")


class CorporateSession(BaseSession):
    supports_message_markup_edit = False  # ЗАГЛУШКА Льва: нет API снятия кнопок и реальных ID отправленных сообщений.
    def __init__(self, adapter):
        super().__init__()
        self.adapter = adapter
        self.supports_message_markup_edit = callable(getattr(adapter, "clear_buttons", None))
        self.sequence = itertools.count(1)

    async def close(self):
        pass  # HTTP-сессией владеет CorporateAdapter, закрывается в main.

    async def download(self, file_id, destination=None, timeout=30,
                       chunk_size=65536, seekable=True):
        """Загрузка файла из корпоративного мессенджера вместо Telegram API."""
        getter = getattr(self.adapter, "download_file", None)
        if not callable(getter):
            raise NotImplementedError("Corporate file download API not available")
        content = await getter(str(file_id))
        if destination is None:
            from aiogram.types import BufferedInputFile
            return BufferedInputFile(content, filename=str(file_id))
        destination.write(content)
        try:
            destination.seek(0)
        except Exception:
            pass
        return None

    async def stream_content(self, *args, **kwargs):
        raise NotImplementedError("Corporate streaming API not available")
        yield b""  # интерфейс BaseSession требует async generator

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return User(id=bot.id, is_bot=True, first_name="Corporate", username="corporate_bot", active_usernames=[])
        if isinstance(method, AnswerCallbackQuery):
            return True  # локальное подтверждение Dispatcher, Telegram не вызывается
        if isinstance(method, EditMessageReplyMarkup) and self.supports_message_markup_edit:
            if method.reply_markup is not None:
                raise NotImplementedError("Only removing markup is supported")
            await self.adapter.clear_buttons(method.chat_id, method.message_id)
            return True
        if isinstance(method, SendDocument) and callable(getattr(self.adapter, "send_document", None)):
            doc = method.document
            filename = getattr(doc, "filename", None) or "file.csv"
            if hasattr(doc, "data"):
                content = bytes(doc.data)
            elif hasattr(doc, "path"):
                from pathlib import Path
                content = Path(doc.path).read_bytes()
            else:
                raise NotImplementedError("Unsupported document input type")
            post_id = await self.adapter.send_document(method.chat_id, filename, content, method.caption or "")
            if not post_id:
                raise OSError("Corporate document delivery failed")
            return message(method.chat_id, post_id, method.caption)
        if isinstance(method, (SendMessage, EditMessageText)):
            keyboard = method.reply_markup
            if keyboard is not None:
                keyboard = keyboard.model_dump(mode="json", exclude_unset=True)
            if isinstance(method, SendMessage):
                if callable(getattr(self.adapter, "send_post", None)):
                    post_id = await self.adapter.send_post(method.chat_id, method.text, keyboard)
                    if not post_id:
                        raise OSError("Corporate message delivery failed")
                    return message(method.chat_id, post_id, method.text)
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
    runner = None
    tasks = set()

    async def dispatch(event, sequence):
        try:
            await dp.feed_update(bot, normalize_for_dispatcher(event, sequence))
        except Exception:
            logger.exception("Corporate dispatch failed")

    try:
        webhook_app = getattr(adapter, "webhook_app", None)
        if webhook_app and (
            getattr(adapter, "update_mode", None) == "webhook"
            or getattr(adapter, "needs_webhook_server", False)
        ):
            from aiohttp import web
            runner = web.AppRunner(webhook_app())
            await runner.setup()
            await web.TCPSite(runner, os.environ.get("CORP_LISTEN_HOST", "127.0.0.1"),
                              int(os.environ.get("CORP_LISTEN_PORT", "8081"))).start()
        await dp.emit_startup(bot=bot)
        logger.info("corporate adapter started")
        logging.getLogger("cunitar.corporate").info("corporate adapter started")
        for sequence in itertools.count(1):
            if stop.is_set():
                break
            try:
                event = await adapter.get_update()
                if event is not None:
                    # Один receiver продолжает читать ответы, пока handler ждёт ask_confirm.
                    # Блокировки FSM/пользователя остаются в ActionMiddleware.
                    if len(tasks) >= 64:
                        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    task = asyncio.create_task(dispatch(event, sequence))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Corporate update failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_interval)
            except TimeoutError:
                pass
    finally:
        if runner:
            await runner.cleanup()
        if tasks:
            # При управляемом stop завершаем уже принятые короткие действия;
            # долгие ожидания отменяем, чтобы shutdown не зависал.
            _, pending = await asyncio.wait(tasks, timeout=1)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        await dp.emit_shutdown(bot=bot)
        await bot.session.close()
