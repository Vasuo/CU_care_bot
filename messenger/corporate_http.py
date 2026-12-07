"""Корпоративный шлюз проекта. Контракт /api/*, не нативный API Time/1С/Битрикс."""
import asyncio
import hmac
import logging
import secrets
from collections import OrderedDict

import aiohttp
from aiohttp import web

logger = logging.getLogger(__name__)


class CorporateAdapter:
    def __init__(self, corp_url="", corp_token="", http_timeout=10.0, *,
                 confirm_timeout=60, update_mode="poll", webhook_token="", queue_size=256):
        if update_mode not in {"poll", "webhook"}:
            raise ValueError("CORP_UPDATE_MODE must be poll or webhook")
        if update_mode == "webhook" and not webhook_token:
            raise ValueError("CORP_WEBHOOK_TOKEN required for webhook mode")
        self.corp_url = corp_url.rstrip("/")
        self.corp_token = corp_token
        self.http_timeout = http_timeout
        self.confirm_timeout = confirm_timeout
        self.update_mode = update_mode
        self.webhook_token = webhook_token
        self._session = None
        self._confirmations = {}
        self._events = asyncio.Queue(maxsize=queue_size)
        self._seen = OrderedDict()

    async def _get_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {self.corp_token}"},
                timeout=aiohttp.ClientTimeout(total=self.http_timeout))
        return self._session

    async def _post(self, path, payload):
        if not self.corp_url or not self.corp_token:
            return False
        try:
            session = await self._get_session()
            async with session.post(self.corp_url + path, json=payload, allow_redirects=False) as response:
                if response.status not in {200, 201, 204}:
                    return False
                if response.status == 204:
                    return True
                data = await response.json()
                return isinstance(data, dict) and data.get("ok") is True
        except (aiohttp.ClientError, OSError, ValueError, asyncio.TimeoutError):
            # Не выводим URL, тело ответа и токены. Отправку не повторяем:
            # при потере ответа сервер мог уже создать сообщение.
            logger.warning("Corporate HTTP request failed")
            return False

    @staticmethod
    def keyboard(value):
        return value.model_dump(mode="json", exclude_unset=True) if hasattr(value, "model_dump") else value

    async def send_message(self, user_id, text, keyboard=None):
        return await self._post("/api/messages/send", {"user_id": user_id, "text": text, "keyboard": self.keyboard(keyboard)})

    async def edit_message(self, user_id, message_id, text, keyboard=None):
        return await self._post("/api/messages/edit", {"user_id": user_id, "message_id": message_id,
                                                      "text": text, "keyboard": self.keyboard(keyboard)})

    async def ask_confirm(self, user_id, text):
        if user_id in self._confirmations:
            return False
        token = secrets.token_hex(6)
        future = asyncio.get_running_loop().create_future()
        self._confirmations[user_id] = (token, future)
        from messenger.keyboards import keyboards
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

    def resolve(self, user_id, value):
        parts = (value or "").split(":")
        pending = self._confirmations.get(user_id)
        if len(parts) != 3 or parts[0] != "confirm" or parts[2] not in {"yes", "no"}:
            return False
        if not pending or pending[0] != parts[1] or pending[1].done():
            return False
        pending[1].set_result(parts[2] == "yes")
        return True

    def resolve_confirm(self, callback):
        return self.resolve(callback.from_user.id, callback.data)

    @staticmethod
    def normalize(data):
        from messenger.adapters import NormalizedUpdate
        if not isinstance(data, dict) or type(data.get("user_id")) is not int or data["user_id"] <= 0:
            raise ValueError("Invalid corporate user_id")
        text, callback = data.get("text"), data.get("callback_data")
        if text is not None and (not isinstance(text, str) or not text or len(text) > 16000):
            raise ValueError("Invalid text")
        if callback is not None and (not isinstance(callback, str) or not callback or len(callback.encode()) > 64):
            raise ValueError("Invalid callback")
        if (text is None) == (callback is None):
            raise ValueError("Expected text or callback")
        for field in ("message_id", "chat_id"):
            if data.get(field) is not None and (type(data[field]) is not int or data[field] <= 0):
                raise ValueError("Invalid ID")
        if callback and data.get("message_id") is None:
            raise ValueError("Callback requires real message_id")
        if data.get("chat_id", data["user_id"]) not in {None, data["user_id"]}:
            raise ValueError("Only direct chats supported")
        return NormalizedUpdate(data["user_id"], text, callback, data.get("message_id"), data.get("chat_id"))

    async def receive(self, request):
        expected = f"Bearer {self.webhook_token}"
        if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), expected.encode()):
            raise web.HTTPUnauthorized()
        try:
            data = await request.json()
            event = self.normalize(data)
            event_id = data.get("event_id")
            if not isinstance(event_id, str) or not 1 <= len(event_id) <= 128:
                raise ValueError("event_id required")
        except (ValueError, TypeError):
            raise web.HTTPBadRequest()
        if event_id in self._seen:
            return web.json_response({"ok": True})
        if event.callback_data and event.callback_data.startswith("confirm:"):
            self.resolve(event.user_id, event.callback_data)
        else:
            try:
                self._events.put_nowait(event)
            except asyncio.QueueFull:
                raise web.HTTPServiceUnavailable()
        self._seen[event_id] = True
        while len(self._seen) > 4096:
            self._seen.popitem(last=False)
        return web.json_response({"ok": True})

    def webhook_app(self):
        app = web.Application(client_max_size=64 * 1024)
        app.router.add_post("/corporate/events", self.receive)
        return app

    async def get_update(self):
        if self.update_mode == "webhook":
            try:
                return await asyncio.wait_for(self._events.get(), .25)
            except TimeoutError:
                return None
        if not self.corp_url or not self.corp_token:
            return None
        try:
            session = await self._get_session()
            async with session.get(self.corp_url + "/api/updates", allow_redirects=False) as response:
                if response.status == 204:
                    return None
                if response.status != 200:
                    return None
                data = await response.json()
                if not data:
                    return None
                event = self.normalize(data)
                if event.callback_data and event.callback_data.startswith("confirm:"):
                    self.resolve(event.user_id, event.callback_data)
                    return None
                return event
        except (aiohttp.ClientError, OSError, ValueError, asyncio.TimeoutError):
            logger.warning("Corporate receive failed")
            return None

    async def close(self):
        for _, future in self._confirmations.values():
            if not future.done():
                future.cancel()
        self._confirmations.clear()
        if self._session and not self._session.closed:
            await self._session.close()
