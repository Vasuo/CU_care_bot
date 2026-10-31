"""
Абстракция мессенджера и реализация Telegram.
Здесь фиксируется интерфейс MessengerAdapter (Лев).

TelegramAdapter (неделя 1): реализация интерфейса Льва.
CorporateAdapter (неделя 4, Лев): заглушка, чтобы не сломать main.py.
"""

from __future__ import annotations

import abc
import logging
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class NormalizedUpdate:
    """Общий формат обновления — единый для всех адаптеров.

    Поля нормализованы так, чтобы handler'ы не знали о конкретном мессенджере.
    """
    user_id: int
    text: Optional[str] = None
    callback_data: Optional[str] = None
    message_id: Optional[int] = None
    chat_id: Optional[int] = None


class MessengerAdapter(abc.ABC):
    """Интерфейс мессенджера (фиксирует Лев).

    Все адаптеры (Telegram, Corporate) обязаны реализовать этот контракт.
    """

    @abc.abstractmethod
    def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        """Отправить текстовое сообщение пользователю.

        Args:
            user_id: id получателя.
            text: текст сообщения.
            keyboard: клавиатура (InlineKeyboardMarkup / ReplyKeyboardMarkup или None).

        Returns:
            True — доставлено, False — ошибка/неудача.
        """

    @abc.abstractmethod
    def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        """Изменить ранее отправленное сообщение."""

    @abc.abstractmethod
    def ask_confirm(self, user_id: int, text: str) -> bool:
        """Прислать подтверждение 'Да'/'Нет' и вернуть выбор пользователя.

        Returns:
            True — пользователь нажал 'Да', False — 'Нет' или таймаут.
        """

    @abc.abstractmethod
    def get_update(self) -> Optional[NormalizedUpdate]:
        """Получить одно обновление (polling) / преобразовать webhook-сообщение.

        Возвращает NormalizedUpdate или None (если нужно ждать).
        """


class TelegramAdapter(MessengerAdapter):
    """Реализация MessengerAdapter для Telegram (aiogram 3.x).

    Ответственность недели 1:
        - наследует/реализует MessengerAdapter
        - send_message / edit_message / ask_confirm / get_update
        - try/except вокруг вызовов Telegram API: ошибка -> лог в action_log, возврат False
        - нормализация Update -> общий формат
        - НЕ знает о сервисах и БД
    """

    def __init__(self, bot_token: str):
        import aiogram
        from aiogram import Bot, Dispatcher
        from aiogram.client.default import DefaultBotProperties
        from aiogram.enums import ParseMode

        self.bot_token = bot_token
        self.bot: Optional[Bot] = None
        self.dispatcher: Optional[Dispatcher] = None
        self._initialized = False

        # Логи действий адаптера (отдельный логгер, ведёт Васко/Лев по договорённости)
        self.action_log = logging.getLogger("cunitar.adapter.telegram")
        self.action_log.addHandler(logging.StreamHandler())
        self.action_log.setLevel(logging.DEBUG)

    # ----------------MessengerAdapter ----------------

    def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        """Отправить сообщение. Сетевая ошибка -> лог, False (бот не падает)."""
        try:
            if not self._ensure_bot():
                return False
            kwargs: dict[str, Any] = {"chat_id": user_id, "text": text, "parse_mode": ParseMode.HTML}
            if keyboard is not None:
                kwargs["reply_markup"] = keyboard
            result = self.bot.send_message(**kwargs)
            self.action_log.info("sent message to %s", user_id)
            return bool(result)
        except Exception as e:
            self.action_log.error("send_message failed for user %s: %s", user_id, repr(e))
            return False

    def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        try:
            if not self._ensure_bot():
                return False
            kwargs: dict[str, Any] = {"chat_id": user_id, "message_id": message_id, "text": text}
            if keyboard is not None:
                kwargs["reply_markup"] = keyboard
            result = self.bot.edit_message_text(**kwargs)
            self.action_log.info("edited message %s for user %s", message_id, user_id)
            return bool(result)
        except Exception as e:
            self.action_log.error("edit_message failed for user %s msg %s: %s", user_id, message_id, repr(e))
            return False

    def ask_confirm(self, user_id: int, text: str) -> bool:
        """Прислать 'Да'/'Нет'. Возвращает выбор.
        TODO (Лев): реализовать через FSM-ожидание подтверждения.
        Пока заглушка: отправляет клавиатуру и возвращает False (ждать ответа в handle)."""
        keyboard = keyboards.confirm_keyboard()
        success = self.send_message(user_id, text, keyboard=keyboard)
        if not success:
            self.action_log.warning("confirm not delivered to user %s", user_id)
            return False
        # Заглушка: реальный ask_confirm будет собирать FSM-состояние 'waiting_for_confirm'.
        # Handler'ы должны сами ждать callback 'confirm:yes'/'confirm:no'.
        return False

    def get_update(self) -> Optional[NormalizedUpdate]:
        """Получить следующее обновление из очереди (должно собираться в dispatcher).
        TODO (Лев): реализовать polling или webhook-маршрутизацию.
        """
        # Заглушка: в рамках недели 1 обновление берётся через dispatcher (см. main.py).
        return None

    def _ensure_bot(self) -> bool:
        """Инициализировать Bot/Dispatcher если не готовы."""
        if self._initialized:
            return self.bot is not None
        try:
            import aiogram
            from aiogram import Bot, Dispatcher
            from aiogram.client.default import DefaultBotProperties
            from aiogram.enums import ParseMode

            self.bot = Bot(token=self.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            self.dispatcher = Dispatcher()
            self._initialized = True
            return True
        except Exception as e:
            self.action_log.error("failed to init Telegram Bot: %s", repr(e))
            return False

    # ---------------- вспомогательные ----------------

    def normalize_update(self, update: Any) -> NormalizedUpdate:
        """Нормализовать Telegram Update -> общий формат."""
        try:
            if update.message:
                m = update.message
                return NormalizedUpdate(
                    user_id=m.from_user.id,
                    text=m.text,
                    message_id=m.message_id,
                    chat_id=m.chat.id,
                )
            if update.callback_query:
                cq = update.callback_query
                return NormalizedUpdate(
                    user_id=cq.from_user.id,
                    callback_data=cq.data,
                    message_id=cq.message.message_id,
                    chat_id=cq.message.chat.id,
                )
        except Exception as e:
            self.action_log.error("normalize_update error: %s", repr(e))
        # fallback
        from .keyboards import keyboards
        if update:
            return NormalizedUpdate(user_id=getattr(getattr(update, "from_user", None), "id", 0))
        return NormalizedUpdate(user_id=0)


class CorporateAdapter(MessengerAdapter):
    """Заглушка CorporateAdapter (Лев, неделя 4).

    Пока не реализована — main.py переключается сюда по settings.MESSENGER == 'corporate'.
    Заменить тело на интеграцию с корпоративным мессенджером.
    """

    def __init__(self, config: Optional[dict[str, Any]] = None):
        self.config = config or {}
        self.action_log = logging.getLogger("cunitar.adapter.corporate")
        self.action_log.setLevel(logging.DEBUG)

    def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        self.action_log.warning("CorporateAdapter.send_message: ЗАГЛУШКА (Лев, неделя 4) - user=%s", user_id)
        return False

    def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        self.action_log.warning("CorporateAdapter.edit_message: ЗАГЛУШКА (Лев, неделя 4)")
        return False

    def ask_confirm(self, user_id: int, text: str) -> bool:
        self.action_log.warning("CorporateAdapter.ask_confirm: ЗАГЛУШКА (Лев, неделя 4)")
        return False

    def get_update(self) -> Optional[NormalizedUpdate]:
        self.action_log.warning("CorporateAdapter.get_update: ЗАГЛУШКА (Лев, неделя 4)")
        return None
