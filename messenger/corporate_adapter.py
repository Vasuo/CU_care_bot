from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional
import aiohttp

# Импортируем базовые классы из общего модуля адаптеров
from messenger.adapter import MessengerAdapter, NormalizedUpdate

logger = logging.getLogger("cunitar.action_log")


class CorporateAdapter(MessengerAdapter):
    """
    Реализация корпоративного адаптера (1С / Битрикс) для задач Льва (Неделя 2).
    """

    def __init__(
        self,
        corp_url: str,
        corp_token: str,
        http_timeout: float = 10.0,
        confirm_timeout: float = 60.0
    ):
        self.corp_url = corp_url.rstrip("/") if corp_url else ""
        self.corp_token = corp_token
        self.http_timeout = http_timeout
        self.confirm_timeout = confirm_timeout
        self._session: Optional[aiohttp.ClientSession] = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """Создает или возвращает существующую aiohttp сессию с авторизацией."""
        if self._session is None or self._session.closed:
            headers = {
                "Authorization": f"Bearer {self.corp_token}",
                "Content-Type": "application/json"
            }
            self._session = aiohttp.ClientSession(
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=self.http_timeout)
            )
        return self._session

    async def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        """
        Реальный вызов API для отправки сообщения.
        При сетевой ошибке делает 1 ретрай, ловит исключения, возвращает False и не роняет бота.
        """
        if not self.corp_url or not self.corp_token:
            logger.warning("[CorporateAdapter] send_message skipped: URL or Token not configured.")
            return False

        url = f"{self.corp_url}/api/messages/send"
        payload = {
            "user_id": user_id,
            "text": text,
            "keyboard": keyboard
        }

        for attempt in range(2):  # Основная попытка + 1 ретрай
            try:
                session = await self._get_session()
                async with session.post(url, json=payload) as response:
                    if response.status == 200:
                        return True
                    logger.warning("Corporate send_message failed: status=%s, user=%s", response.status, user_id)
            except Exception:
                if attempt == 1:
                    logger.exception("Corporate send_message network error after retry: user=%s", user_id)
                continue
        return False

    async def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        """Редактирование ранее отправленного сообщения."""
        if not self.corp_url or not self.corp_token:
            return False

        url = f"{self.corp_url}/api/messages/edit"
        payload = {
            "user_id": user_id,
            "message_id": message_id,
            "text": text,
            "keyboard": keyboard
        }
        try:
            session = await self._get_session()
            async with session.post(url, json=payload) as response:
                if response.status == 200:
                    return True
                logger.warning("Corporate edit_message failed: status=%s, message=%s", response.status, message_id)
        except Exception:
            logger.exception("Corporate edit_message network error: message=%s", message_id)
        return False

    async def ask_confirm(self, user_id: int, text: str) -> bool:
        """
        Запрос подтверждения «Да/Нет». Отправляет сообщение с кнопками
        и ожидает ответа в течение confirm_timeout.
        """
        confirm_keyboard = {
            "buttons": [
                {"text": "Да", "callback": "confirm:yes"},
                {"text": "Нет", "callback": "confirm:no"}
            ]
        }

        if not await self.send_message(user_id, text, keyboard=confirm_keyboard):
            return False

        start_time = asyncio.get_running_loop().time()
        while (asyncio.get_running_loop().time() - start_time) < self.confirm_timeout:
            update = await self.get_update()
            if update and update.user_id == user_id and update.callback_data:
                parts = update.callback_data.split(":")
                if len(parts) >= 2 and parts[0] == "confirm":
                    return parts[1] == "yes"
            await asyncio.sleep(2.0)

        return False

    async def get_update(self) -> NormalizedUpdate | None:
        """Получение входящих обновлений от корпоративного мессенджера."""
        if not self.corp_url or not self.corp_token:
            return None

        url = f"{self.corp_url}/api/updates"
        try:
            session = await self._get_session()
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    if data and isinstance(data, dict):
                        return NormalizedUpdate(
                            user_id=data.get("user_id"),
                            text=data.get("text"),
                            callback_data=data.get("callback_data"),
                            message_id=data.get("message_id"),
                            chat_id=data.get("chat_id")
                        )
        except Exception:
            logger.exception("Corporate get_update failed")
        return None

    async def close(self) -> None:
        """Корректное закрытие сетевой сессии."""
        if self._session and not self._session.closed:
            await self._session.close()
