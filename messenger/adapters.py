"""Асинхронный контракт интеграции; сервисы и БД адаптеру неизвестны.

MessengerAdapter — временный контракт до согласования с Львом.
CorporateAdapter — заглушка Льва. TelegramAdapter — часть Вовы.
"""
from __future__ import annotations

import abc
import asyncio
import logging
import secrets
from dataclasses import dataclass
from typing import Any

from aiogram import Bot
from aiogram.types import Update, CallbackQuery
from messenger.keyboards import keyboards


@dataclass
class NormalizedUpdate:
    user_id: int
    text: str | None = None
    callback_data: str | None = None
    message_id: int | None = None
    chat_id: int | None = None


class MessengerAdapter(abc.ABC):
    @abc.abstractmethod
    async def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool: ...

    @abc.abstractmethod
    async def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool: ...

    @abc.abstractmethod
    async def ask_confirm(self, user_id: int, text: str) -> bool: ...

    @abc.abstractmethod
    async def get_update(self) -> NormalizedUpdate | None: ...


class TelegramAdapter(MessengerAdapter):
    def __init__(self, bot_token: str, *, bot: Bot | None = None, confirm_timeout: float = 60):
        self.bot = bot if bot is not None else Bot(token=bot_token)
        self.action_log = logging.getLogger("cunitar.action_log")
        self.confirm_timeout = confirm_timeout
        self._confirmations: dict[int, tuple[str, asyncio.Future]] = {}

    async def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        try:
            await self.bot.send_message(chat_id=user_id, text=text, reply_markup=keyboard)
            return True
        except Exception:
            self.action_log.exception("send_message failed: user=%s", user_id)
            return False

    async def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        try:
            await self.bot.edit_message_text(chat_id=user_id, message_id=message_id,
                                             text=text, reply_markup=keyboard)
            return True
        except Exception:
            self.action_log.exception("edit_message failed: user=%s message=%s", user_id, message_id)
            return False

    async def ask_confirm(self, user_id: int, text: str) -> bool:
        if user_id in self._confirmations:
            return False
        token = secrets.token_hex(6)
        future = asyncio.get_running_loop().create_future()
        self._confirmations[user_id] = (token, future)
        try:
            if not await self.send_message(user_id, text, keyboards.confirm_keyboard(token)):
                return False
            return await asyncio.wait_for(future, self.confirm_timeout)
        except TimeoutError:
            return False
        finally:
            self._confirmations.pop(user_id, None)
            if not future.done():
                future.cancel()

    def resolve_confirm(self, callback: CallbackQuery) -> bool:
        parts = (callback.data or "").split(":")
        pending = self._confirmations.get(callback.from_user.id)
        if len(parts) != 3 or parts[0] != "confirm" or parts[2] not in ("yes", "no"):
            return False
        if not pending or parts[1] != pending[0] or pending[1].done():
            return False
        pending[1].set_result(parts[2] == "yes")
        return True

    async def get_update(self) -> NormalizedUpdate | None:
        """Обновления доставляет Dispatcher.start_polling; второй polling не запускаем."""
        return None

    def normalize_update(self, update: Update) -> NormalizedUpdate | None:
        if update.message and update.message.from_user:
            m = update.message
            return NormalizedUpdate(m.from_user.id, m.text, message_id=m.message_id, chat_id=m.chat.id)
        if update.callback_query:
            c = update.callback_query
            m = c.message
            return NormalizedUpdate(c.from_user.id, callback_data=c.data,
                                    message_id=m.message_id if m else None,
                                    chat_id=m.chat.id if m else None)
        return None

    async def close(self) -> None:
        for _, future in self._confirmations.values():
            if not future.done():
                future.cancel()
        await self.bot.session.close()


class CorporateAdapter(MessengerAdapter):
    """ЗАГЛУШКА Льва: корпоративный транспорт ещё не подключён."""
    async def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        return False

    async def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        return False

    async def ask_confirm(self, user_id: int, text: str) -> bool:
        return False

    async def get_update(self) -> NormalizedUpdate | None:
        return None
