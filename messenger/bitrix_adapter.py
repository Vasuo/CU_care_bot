"""Битрикс24 imbot.v2, вариант B задания. Только личные чаты, OAuth REST.

События проверяются по application_token. Команды клавиатуры связаны с
пользователем и реальным ID исходящего сообщения через случайный ticket.
"""
import asyncio
import hmac
import logging
import re
import secrets
from collections import OrderedDict
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from messenger.adapters import CorporateAdapter, NormalizedUpdate

logger = logging.getLogger(__name__)


def positive(value):
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise ValueError("Expected positive ID")
    return int(value)


def expand_form(form):
    result = {}
    for key, value in form.items():
        keys = re.findall(r"[^\[\]]+", key)
        if not keys or len(keys) > 10:
            raise ValueError("Invalid form key")
        node = result
        for part in keys[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError("Conflicting form key")
        if keys[-1] in node:
            raise ValueError("Duplicate form key")
        node[keys[-1]] = value
    return result


class BitrixAdapter(CorporateAdapter):
    def __init__(self, corp_url="", corp_token="", http_timeout=10, *, bot_id=0,
                 bot_token="", command="cu_action", **kwargs):
        super().__init__(corp_url, corp_token, http_timeout, **kwargs)
        parsed = urlsplit(corp_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
            raise ValueError("CORP_URL must be an HTTP(S) REST URL without credentials/query")
        self.bot_id = positive(bot_id)
        if not corp_token:
            raise ValueError("CORP_TOKEN is required")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", command):
            raise ValueError("Invalid CORP_COMMAND")
        self.bot_token = bot_token
        self.command = command
        self.offset = 0
        self.tickets = OrderedDict()
        self.message_owners = OrderedDict()

    async def api(self, method, params):
        payload = {"botId": self.bot_id, "auth": self.corp_token, **params}
        if self.bot_token:
            payload["botToken"] = self.bot_token
        for attempt in range(2):
            try:
                session = await self._get_session()
                async with session.post(f"{self.corp_url}/{method}", json=payload, allow_redirects=False) as response:
                    if response.status != 200:
                        logger.warning("Bitrix API refused request: status=%s", response.status)
                        return None
                    body = await response.json()
                    if not isinstance(body, dict) or "error" in body:
                        logger.warning("Bitrix API returned an error")
                        return None
                    return body.get("result")
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                # Требование C2: один повтор сетевого сбоя. Без серверной
                # идемпотентности возможен дубль, если потерян ответ на send.
                if attempt:
                    logger.warning("Bitrix network failure after retry")
            except ValueError:
                logger.warning("Invalid Bitrix API response")
                return None
        return None

    def prepare_keyboard(self, user_id, keyboard):
        keyboard = self.keyboard(keyboard) or {}
        buttons, tickets = [], []
        for row in keyboard.get("inline_keyboard", keyboard.get("keyboard", [])):
            if buttons:
                buttons.append({"TYPE": "NEWLINE"})
            for button in row:
                ticket = secrets.token_hex(16)
                self.tickets[ticket] = [positive(user_id), button.get("callback_data"), button["text"], None]
                tickets.append(ticket)
                buttons.append({"TEXT": button["text"], "COMMAND": self.command,
                                "COMMAND_PARAMS": ticket, "BLOCK": "N"})
        while len(self.tickets) > 4096:
            self.tickets.popitem(last=False)
        return {"BOT_ID": self.bot_id, "BUTTONS": buttons}, tickets

    async def send_post(self, user_id, text, keyboard=None):
        user_id = positive(user_id)
        if not text or len(text) > 20000:
            return None
        markup, tickets = self.prepare_keyboard(user_id, keyboard)
        result = await self.api("imbot.v2.Chat.Message.send", {
            "dialogId": str(user_id), "fields": {"message": text, "keyboard": markup}})
        try:
            message_id = positive(result["id"])
        except (ValueError, KeyError, TypeError):
            for ticket in tickets:
                self.tickets.pop(ticket, None)
            return None
        for ticket in tickets:
            self.tickets[ticket][3] = message_id
        self.message_owners[message_id] = user_id
        while len(self.message_owners) > 4096:
            self.message_owners.popitem(last=False)
        return message_id

    async def send_message(self, user_id, text, keyboard=None):
        return bool(await self.send_post(user_id, text, keyboard))

    async def edit_message(self, user_id, message_id, text, keyboard=None):
        if self.message_owners.get(message_id) != user_id or len(text) > 20000:
            return False
        markup, tickets = self.prepare_keyboard(user_id, keyboard)
        result = await self.api("imbot.v2.Chat.Message.update", {
            "messageId": message_id, "fields": {"message": text, "keyboard": markup}})
        success = isinstance(result, dict) and result.get("result") is True
        for ticket in tickets:
            if success:
                self.tickets[ticket][3] = message_id
            else:
                self.tickets.pop(ticket, None)
        return success

    async def clear_buttons(self, user_id, message_id):
        if self.message_owners.get(message_id) != user_id:
            raise ValueError("Message owner is unknown")
        result = await self.api("imbot.v2.Chat.Message.update", {
            "messageId": message_id, "fields": {"keyboard": []}})
        if not isinstance(result, dict) or result.get("result") is not True:
            raise OSError("Bitrix keyboard update failed")

    def normalize_bitrix(self, body):
        kind = body.get("event", body.get("type"))
        data = body["data"]
        if positive(data["bot"]["id"]) != self.bot_id:
            raise ValueError("Unexpected bot")
        if kind not in {"ONIMBOTV2MESSAGEADD", "ONIMBOTV2COMMANDADD", "ONIMBOTV2JOINCHAT"}:
            return None
        user = data["user"]
        if user.get("bot") not in {None, False, "0", 0} or data["chat"].get("type") != "private":
            return None
        user_id = positive(user["id"])
        if str(data["chat"]["dialogId"]) != str(user_id):
            raise ValueError("Mismatched private dialog")
        if kind == "ONIMBOTV2JOINCHAT":
            return NormalizedUpdate(user_id, text="/start", chat_id=user_id)
        message = data["message"]
        message_id = positive(message["id"])
        if kind == "ONIMBOTV2COMMANDADD":
            command = data["command"]
            if command.get("context") != "keyboard" or command.get("command", "").lstrip("/") != self.command:
                return None
            ticket = self.tickets.get(command.get("params"))
            if not ticket or ticket[0] != user_id or ticket[3] is None:
                return None
            return NormalizedUpdate(user_id, text=None if ticket[1] else ticket[2],
                                    callback_data=ticket[1], message_id=ticket[3], chat_id=user_id)
        if positive(message["authorId"]) != user_id:
            raise ValueError("Mismatched author")
        return self.normalize({"user_id": user_id, "text": message["text"],
                               "message_id": message_id, "chat_id": user_id})

    async def receive(self, request):
        try:
            body = await request.json() if request.content_type == "application/json" else expand_form(await request.post())
            token = body.get("auth", {}).get("application_token", "")
            if not isinstance(token, str) or not self.webhook_token or not hmac.compare_digest(token.encode(), self.webhook_token.encode()):
                raise web.HTTPUnauthorized()
            event = self.normalize_bitrix(body)
            if event is None:
                return web.json_response({"ok": True})
            # MESSAGEADD идемпотентен по ID сообщения. Нажатия статических кнопок
            # могут повторяться намеренно; одноразовость операций проверяет FSM.
            key = (body.get("event"), body["data"].get("message", {}).get("id"))
            if key[0] == "ONIMBOTV2MESSAGEADD" and key in self._seen:
                return web.json_response({"ok": True})
            if event.callback_data and event.callback_data.startswith("confirm:"):
                self.resolve(event.user_id, event.callback_data)
            else:
                self._events.put_nowait(event)
            if key[0] == "ONIMBOTV2MESSAGEADD":
                self._seen[key] = True
                while len(self._seen) > 4096:
                    self._seen.popitem(last=False)
            return web.json_response({"ok": True})
        except asyncio.QueueFull:
            raise web.HTTPServiceUnavailable()
        except (ValueError, TypeError, KeyError, AttributeError):
            raise web.HTTPBadRequest()

    def webhook_app(self):
        from corp.webhook import create_app
        return create_app(self)

    async def get_update(self):
        if self.update_mode == "webhook":
            return await super().get_update()
        if not self._events.empty():
            return self._events.get_nowait()
        result = await self.api("imbot.v2.Event.get", {"offset": self.offset, "limit": 100})
        try:
            if result is None:
                return None
            batch = [self.normalize_bitrix(body) for body in result["events"]]
            next_offset = int(result["nextOffset"])
            if len([event for event in batch if event is not None]) > self._events.maxsize:
                raise ValueError("Event batch too large")
            for event in batch:
                if event is not None:
                    if event.callback_data and event.callback_data.startswith("confirm:"):
                        self.resolve(event.user_id, event.callback_data)
                    else:
                        self._events.put_nowait(event)
            self.offset = next_offset
        except (ValueError, TypeError, KeyError, asyncio.QueueFull):
            logger.warning("Invalid Bitrix event batch; offset not advanced")
        return self._events.get_nowait() if not self._events.empty() else None
