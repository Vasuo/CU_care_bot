"""Адаптер корпоративного мессенджера Time (Т-Банк, архитектура Mattermost, API v4).

Документация: https://time-messenger.ru/documentation/

Транспорт:
- Исходящие сообщения/редактирование/файлы: REST API v4 (`Authorization: Bearer <CORP_TOKEN>`).
- Входящие личные сообщения (DM, channel_type == "D"): WebSocket `/api/v4/websocket`
  (`authentication_challenge` -> события `posted`).
- Нажатия на интерактивные кнопки (`props.attachments[].actions[]`): HTTP POST
  `PostActionIntegrationRequest` на `/time/action` (webhook), ответ — `PostActionIntegrationResponse`.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import hashlib
import hmac
import itertools
import json
import logging
import re
import secrets
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from messenger.adapters import CorporateAdapter, NormalizedUpdate

logger = logging.getLogger("cunitar.time")


def time_user_id_to_int(raw_id: str | int) -> int:
    """Детерминированное преобразование строкового Time user_id в положительный int.

    Если передан положительный числовой ID (например, в тестах или при числовом маппинге),
    возвращает int(raw_id). Для 26-символьных строковых ID Time вычисляет устойчивый
    53-битный положительный int (безопасный для JSON и SQLite INTEGER).
    """
    if isinstance(raw_id, bool):
        raise ValueError("Invalid Time user_id")
    text = str(raw_id).strip()
    if not text:
        raise ValueError("Empty Time user_id")
    if re.fullmatch(r"[1-9][0-9]*", text):
        return int(text)
    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=7).digest()
    return (int.from_bytes(digest, "big") & ((1 << 53) - 1)) or 1


def _normalize_base_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("CORP_URL must be an HTTP(S) URL without credentials/query")
    if cleaned.endswith("/api/v4"):
        cleaned = cleaned[:-7]
    return cleaned


class TimeAdapter(CorporateAdapter):
    """Нативный адаптер мессенджера Time (API v4: REST + WebSocket + action webhook)."""

    needs_webhook_server = True

    def __init__(
        self,
        corp_url: str = "",
        corp_token: str = "",
        http_timeout: float = 10.0,
        *,
        confirm_timeout: float = 60,
        update_mode: str = "ws",
        webhook_token: str = "",
        action_url: str = "",
        bot_user_id: str = "",
        user_map: dict[int, str] | None = None,
        queue_size: int = 256,
        ws_reconnect_delay: float = 2.0,
        ws_heartbeat: float = 30.0,
    ):
        if update_mode not in {"ws", "webhook"}:
            raise ValueError("TimeAdapter requires CORP_UPDATE_MODE=ws or webhook")
        if not corp_token:
            raise ValueError("CORP_TOKEN is required for TimeAdapter")
        base_url = _normalize_base_url(corp_url)
        # CorporateAdapter валидирует update_mode в {"poll", "webhook"},
        # поэтому базовому классу передаём "webhook" и сохраняем фактический режим ниже.
        super().__init__(
            corp_url=base_url,
            corp_token=corp_token,
            http_timeout=http_timeout,
            confirm_timeout=confirm_timeout,
            update_mode="webhook",
            webhook_token=webhook_token or "time-local-action-token",
            queue_size=queue_size,
        )
        self.update_mode = update_mode
        self._enforce_action_token = bool(webhook_token)
        self.webhook_token = webhook_token
        self.api_base = f"{base_url}/api/v4"
        self.ws_url = (
            ("wss://" if base_url.startswith("https://") else "ws://")
            + base_url.split("://", 1)[1]
            + "/api/v4/websocket"
        )
        self.action_url = action_url.strip() or "http://127.0.0.1:8081/time/action"
        self.bot_user_id = bot_user_id.strip()
        self.ws_reconnect_delay = ws_reconnect_delay
        self.ws_heartbeat = ws_heartbeat

        self._int_to_time_user: dict[int, str] = dict(user_map or {})
        self._dm_channels: dict[str, str] = {}
        self._local_to_post: OrderedDict[int, str] = OrderedDict()
        self._post_to_local: OrderedDict[str, int] = OrderedDict()
        self._post_texts: OrderedDict[int, str] = OrderedDict()
        self._message_owners: OrderedDict[int, int] = OrderedDict()
        self._tickets: OrderedDict[str, list[Any]] = OrderedDict()
        self._msg_seq = itertools.count(1)
        self._ws_task: asyncio.Task | None = None
        self._ws_closing = False

    # ---------------- маппинг ID ----------------

    def register_user(self, raw_time_user_id: str) -> int:
        uid = time_user_id_to_int(raw_time_user_id)
        self._int_to_time_user[uid] = str(raw_time_user_id)
        return uid

    def resolve_time_user_id(self, user_id: int | str) -> str:
        if isinstance(user_id, str) and not re.fullmatch(r"[1-9][0-9]*", user_id):
            return user_id
        uid = int(user_id)
        return self._int_to_time_user.get(uid, str(uid))

    def _register_post(self, post_id: str, owner_id: int) -> int:
        existing = self._post_to_local.get(post_id)
        if existing is not None:
            self._message_owners[existing] = owner_id
            return existing
        local_id = next(self._msg_seq)
        self._local_to_post[local_id] = post_id
        self._post_to_local[post_id] = local_id
        self._message_owners[local_id] = owner_id
        while len(self._local_to_post) > 4096:
            old_local, old_post = self._local_to_post.popitem(last=False)
            self._post_to_local.pop(old_post, None)
            self._post_texts.pop(old_local, None)
            self._message_owners.pop(old_local, None)
        return local_id

    # ---------------- REST API v4 ----------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        data: Any = None,
        raw_bytes: bool = False,
    ) -> Any:
        url = f"{self.api_base}{path}"
        for attempt in range(2):
            try:
                session = await self._get_session()
                async with session.request(
                    method, url, json=json_body, data=data, allow_redirects=False
                ) as response:
                    if response.status not in {200, 201}:
                        logger.warning("Time API error: %s %s -> %s", method, path, response.status)
                        return None
                    if raw_bytes:
                        return await response.read()
                    return await response.json()
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                if attempt or method.upper() == "POST":
                    logger.warning("Time API network failure: %s %s", method, path)
                    return None
            except ValueError:
                logger.warning("Invalid JSON from Time API: %s %s", method, path)
                return None
        return None

    async def resolve_username(self, login: str) -> str | None:
        """Time ID по логину (без @). None, если пользователь не найден."""
        login = str(login or "").strip().lstrip("@")
        if not login:
            return None
        data = await self._request("GET", f"/users/username/{login}")
        if isinstance(data, dict) and data.get("id"):
            return str(data["id"])
        return None

    def _poll_users(self) -> list[str]:
        """Список Time ID для опроса: провайдер из БД, иначе TIME_POLL_USERS."""
        provider = getattr(self, "poll_users_provider", None)
        if callable(provider):
            try:
                found = [str(x).strip() for x in provider() if x]
                if found:
                    return found
            except Exception:
                logger.exception("Time poll: provider failed, falling back to env")
        import os as _os
        return [x.strip() for x in _os.environ.get("TIME_POLL_USERS", "").split(",") if x.strip()]

    async def ensure_bot_user_id(self) -> str | None:
        if self.bot_user_id:
            return self.bot_user_id
        me = await self._request("GET", "/users/me")
        if isinstance(me, dict) and me.get("id"):
            self.bot_user_id = str(me["id"])
            return self.bot_user_id
        return None

    async def ensure_direct_channel(self, user_id: int | str) -> str | None:
        time_uid = self.resolve_time_user_id(user_id)
        cached = self._dm_channels.get(time_uid)
        if cached:
            return cached
        bot_uid = await self.ensure_bot_user_id()
        if not bot_uid:
            return None
        channel = await self._request("POST", "/channels/direct", json_body=[bot_uid, time_uid])
        if isinstance(channel, dict) and channel.get("id"):
            channel_id = str(channel["id"])
            self._dm_channels[time_uid] = channel_id
            return channel_id
        return None

    def prepare_attachments(self, user_id: int, keyboard: Any) -> tuple[list[dict[str, Any]], list[str]]:
        kb = self.keyboard(keyboard) or {}
        rows = kb.get("inline_keyboard", kb.get("keyboard", []))
        if not rows:
            return [], []
        attachments: list[dict[str, Any]] = []
        tickets: list[str] = []
        for row in rows:
            actions: list[dict[str, Any]] = []
            for idx, button in enumerate(row):
                text = str(button.get("text", "")).strip()
                if not text:
                    continue
                ticket = secrets.token_hex(16)
                cb = button.get("callback_data")
                self._tickets[ticket] = [int(user_id), cb, text, None]
                tickets.append(ticket)
                ctx: dict[str, Any] = {"ticket": ticket}
                if self.webhook_token:
                    ctx["token"] = self.webhook_token
                actions.append({
                    "id": f"btn{idx}{ticket[:8]}",
                    "name": text,
                    "type": "button",
                    "integration": {
                        "url": self.action_url,
                        "context": ctx,
                    },
                })
            if actions:
                attachments.append({"actions": actions})
        while len(self._tickets) > 4096:
            self._tickets.popitem(last=False)
        return attachments, tickets

    async def send_post(self, user_id: int, text: str, keyboard: Any = None) -> int | None:
        if not text or len(text) > 16383:
            return None
        channel_id = await self.ensure_direct_channel(user_id)
        if not channel_id:
            return None
        attachments, tickets = self.prepare_attachments(int(user_id), keyboard)
        payload: dict[str, Any] = {"channel_id": channel_id, "message": text}
        if attachments:
            payload["props"] = {"attachments": attachments}
        result = await self._request("POST", "/posts", json_body=payload)
        if not isinstance(result, dict) or not result.get("id"):
            for ticket in tickets:
                self._tickets.pop(ticket, None)
            return None
        local_id = self._register_post(str(result["id"]), int(user_id))
        self._post_texts[local_id] = text
        for ticket in tickets:
            self._tickets[ticket][3] = local_id
        return local_id

    async def send_message(self, user_id: int, text: str, keyboard: Any = None) -> bool:
        return bool(await self.send_post(user_id, text, keyboard))

    async def edit_message(self, user_id: int, message_id: int, text: str, keyboard: Any = None) -> bool:
        if self._message_owners.get(message_id) != int(user_id) or len(text) > 16383:
            return False
        post_id = self._local_to_post.get(message_id)
        if not post_id:
            return False
        attachments, tickets = self.prepare_attachments(int(user_id), keyboard)
        payload: dict[str, Any] = {
            "message": text,
            "props": {"attachments": attachments},
        }
        result = await self._request("PUT", f"/posts/{post_id}/patch", json_body=payload)
        success = isinstance(result, dict) and bool(result.get("id"))
        if success:
            self._post_texts[message_id] = text
        for ticket in tickets:
            if success:
                self._tickets[ticket][3] = message_id
            else:
                self._tickets.pop(ticket, None)
        return success

    async def clear_buttons(self, user_id: int, message_id: int) -> None:
        if self._message_owners.get(message_id) != int(user_id):
            raise ValueError("Time message owner is unknown")
        post_id = self._local_to_post.get(message_id)
        if not post_id:
            raise ValueError("Time post_id is unknown")
        result = await self._request(
            "PUT",
            f"/posts/{post_id}/patch",
            json_body={"props": {}},
        )
        if not isinstance(result, dict) or not result.get("id"):
            saved_text = self._post_texts.get(message_id)
            if saved_text is not None:
                result = await self._request(
                    "PUT",
                    f"/posts/{post_id}/patch",
                    json_body={"message": saved_text, "props": {}},
                )
        if not isinstance(result, dict) or not result.get("id"):
            result = await self._request(
                "PATCH",
                f"/posts/{post_id}",
                json_body={"props": {}},
            )
        if not isinstance(result, dict) or not result.get("id"):
            raise OSError("Time clear_buttons failed")

    # ---------------- файлы (/api/v4/files) ----------------

    async def upload_file(self, user_id: int, filename: str, content: bytes) -> str | None:
        channel_id = await self.ensure_direct_channel(user_id)
        if not channel_id:
            return None
        form = aiohttp.FormData()
        form.add_field("channel_id", channel_id)
        form.add_field("files", content, filename=filename or "file.csv", content_type="application/octet-stream")
        result = await self._request("POST", "/files", data=form)
        if isinstance(result, dict):
            infos = result.get("file_infos") or []
            if infos and isinstance(infos[0], dict) and infos[0].get("id"):
                return str(infos[0]["id"])
        return None

    async def send_document(
        self, user_id: int, filename: str, content: bytes, caption: str = ""
    ) -> int | None:
        channel_id = await self.ensure_direct_channel(user_id)
        if not channel_id:
            return None
        file_id = await self.upload_file(user_id, filename, content)
        if not file_id:
            return None
        payload: dict[str, Any] = {
            "channel_id": channel_id,
            "message": caption or "",
            "file_ids": [file_id],
        }
        result = await self._request("POST", "/posts", json_body=payload)
        if not isinstance(result, dict) or not result.get("id"):
            return None
        return self._register_post(str(result["id"]), int(user_id))

    async def download_file(self, file_id: str) -> bytes:
        data = await self._request("GET", f"/files/{file_id}", raw_bytes=True)
        if data is None:
            raise OSError(f"Failed to download Time file {file_id}")
        return bytes(data)

    # ---------------- входящий webhook кнопок (/time/action) ----------------

    async def receive_action(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not isinstance(body, dict):
            raise web.HTTPBadRequest()
        context = body.get("context")
        if not isinstance(context, dict):
            raise web.HTTPBadRequest()
        if self._enforce_action_token:
            token = str(context.get("token", ""))
            if not hmac.compare_digest(token.encode("utf-8"), self.webhook_token.encode("utf-8")):
                raise web.HTTPUnauthorized()
        ticket = context.get("ticket")
        raw_user = body.get("user_id")
        if not isinstance(ticket, str) or not raw_user:
            raise web.HTTPBadRequest()
        entry = self._tickets.get(ticket)
        if entry is None:
            # Нажатие на кнопку старой панели: вместо предупреждения
            # отправляем /menu, чтобы пользователь сразу увидел актуальный экран.
            uid_stale = self.register_user(str(raw_user))
            try:
                self._events.put_nowait(NormalizedUpdate(
                    user_id=uid_stale, text="/menu", message_id=None, chat_id=uid_stale))
            except asyncio.QueueFull:
                pass
            return web.json_response({"ephemeral_text": "Обновляю меню…"})
        uid = self.register_user(str(raw_user))
        if body.get("channel_id"):
            self._dm_channels[str(raw_user)] = str(body["channel_id"])
        owner_id, callback_data, button_text, local_msg_id = entry
        if uid != owner_id:
            return web.json_response({"ephemeral_text": "Кнопка принадлежит другому пользователю."}, status=403)
        if local_msg_id is None and body.get("post_id"):
            local_msg_id = self._register_post(str(body["post_id"]), uid)
        if callback_data and str(callback_data).startswith("confirm:"):
            resolved = self.resolve(uid, str(callback_data))
            return web.json_response({
                "ephemeral_text": "Ответ принят" if resolved else "Подтверждение устарело"
            })
        event = NormalizedUpdate(
            user_id=uid,
            text=None if callback_data else button_text,
            callback_data=str(callback_data) if callback_data else None,
            message_id=local_msg_id,
            chat_id=uid,
        )
        try:
            self._events.put_nowait(event)
        except asyncio.QueueFull:
            raise web.HTTPServiceUnavailable()
        return web.json_response({})

    def webhook_app(self) -> web.Application:
        app = web.Application(client_max_size=64 * 1024)
        app.router.add_post("/time/action", self.receive_action)
        return app

    # ---------------- входящий WebSocket (/api/v4/websocket) ----------------

    def handle_ws_event(self, payload: dict[str, Any]) -> NormalizedUpdate | None:
        if payload.get("event") != "posted":
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        if data.get("channel_type") != "D":
            return None
        raw_post = data.get("post")
        if isinstance(raw_post, str):
            try:
                post = json.loads(raw_post)
            except ValueError:
                return None
        elif isinstance(raw_post, dict):
            post = raw_post
        else:
            return None
        post_id = str(post.get("id") or "")
        raw_user = str(post.get("user_id") or "")
        if not post_id or not raw_user:
            return None
        if self.bot_user_id and raw_user == self.bot_user_id:
            return None
        if post.get("type"):
            return None
        if post_id in self._seen:
            return None
        text = post.get("message")
        if not isinstance(text, str) or not text.strip():
            return None
        uid = self.register_user(raw_user)
        channel_id = post.get("channel_id") or (payload.get("broadcast") or {}).get("channel_id")
        if channel_id:
            self._dm_channels[raw_user] = str(channel_id)
        local_msg_id = self._register_post(post_id, uid)
        self._seen[post_id] = True
        while len(self._seen) > 4096:
            self._seen.popitem(last=False)
        return NormalizedUpdate(
            user_id=uid,
            text=text,
            callback_data=None,
            message_id=local_msg_id,
            chat_id=uid,
        )

    async def _get_session(self):
        """Сессия без общего total-таймаута: он обрывает WebSocket."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"Authorization": f"Bearer {self.corp_token}"},
                timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10),
            )
        return self._session

    async def _ws_loop(self) -> None:
        while not self._ws_closing:
            try:
                await self.ensure_bot_user_id()
                session = await self._get_session()
                async with session.ws_connect(
                    self.ws_url, heartbeat=self.ws_heartbeat
                ) as ws:
                    await ws.send_json({
                        "seq": 1,
                        "action": "authentication_challenge",
                        "data": {"token": self.corp_token},
                    })
                    async for msg in ws:
                        if self._ws_closing:
                            break
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            frame = json.loads(msg.data)
                        except ValueError:
                            continue
                        if not isinstance(frame, dict):
                            continue
                        event = self.handle_ws_event(frame)
                        if event is not None:
                            try:
                                self._events.put_nowait(event)
                            except asyncio.QueueFull:
                                logger.warning("Time event queue full, dropping event")
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                if not self._ws_closing:
                    logger.warning("Time WebSocket disconnected, reconnecting")
                    await asyncio.sleep(self.ws_reconnect_delay)
            except Exception:
                if not self._ws_closing:
                    logger.exception("Unexpected Time WebSocket error")
                    await asyncio.sleep(self.ws_reconnect_delay)

    async def _poll_loop(self) -> None:
        """REST-поллинг личных сообщений.

        WS в этом инстансе не присылает posted боту, а /users/{id}/channels
        отдаёт 401. Поэтому DM открываем сами через /channels/direct и читаем
        /channels/{id}/posts?since=... по списку из TIME_POLL_USERS.
        """
        import os as _os
        import time as _time
        await self.ensure_bot_user_id()
        since_map = getattr(self, "_poll_since", None)
        if since_map is None:
            since_map = self._poll_since = {}
        floor = int(_time.time() * 1000)
        users = self._poll_users()
        logger.info("Time poll: %d users configured (source=%s)", len(users),
                    "db" if getattr(self, "poll_users_provider", None) else "env")
        cycle = 0
        while not self._ws_closing:
            cycle += 1
            if cycle % 10 == 0:
                fresh = self._poll_users()
                if fresh != users:
                    logger.info("Time poll: refreshed -> %d users", len(fresh))
                    users = fresh
            try:
                for raw_user in users:
                    if raw_user not in self._dm_channels:
                        ch = await self._request("POST", "/channels/direct",
                                                 json_body=[self.bot_user_id, raw_user])
                        if isinstance(ch, dict) and ch.get("id"):
                            self._dm_channels[raw_user] = str(ch["id"])
                            logger.info("Time poll: DM %s -> %s", raw_user[:8], ch["id"])
                        else:
                            logger.warning("Time poll: cannot open DM for %s", raw_user[:8])
                for raw_user, cid in list(self._dm_channels.items()):
                    since = since_map.get(cid, floor)
                    data = await self._request("GET", f"/channels/{cid}/posts?since={since}&per_page=50")
                    posts = (data or {}).get("posts") or {}
                    for pid, post in posts.items():
                        if pid in self._seen or post.get("user_id") == self.bot_user_id:
                            continue
                        self._seen[pid] = True
                        ts = int(post.get("create_at") or 0)
                        if ts >= since_map.get(cid, 0):
                            since_map[cid] = ts + 1
                        raw = str(post.get("user_id") or "")
                        text = post.get("message")
                        files = post.get("file_ids") or []
                        if not raw or (not (isinstance(text, str) and text.strip()) and not files):
                            continue
                        uid = self.register_user(raw)
                        mid = self._register_post(pid, uid)
                        doc, doc_name, doc_id = None, None, None
                        if files:
                            doc_id = str(files[0])
                            info = await self._request("GET", f"/files/{doc_id}/info")
                            doc_name = (info or {}).get("name") or "upload.csv"
                            try:
                                doc = await self.download_file(doc_id)
                            except Exception:
                                logger.exception("Time poll: file download failed")
                                doc, doc_name, doc_id = None, None, None
                        logger.info("Time poll: event from %s: text=%r file=%r",
                                    raw[:8], (text or "")[:40], doc_name)
                        try:
                            self._events.put_nowait(NormalizedUpdate(
                                user_id=uid, text=text or None, callback_data=None,
                                message_id=mid, chat_id=uid,
                                document=doc, document_name=doc_name, document_id=doc_id))
                        except asyncio.QueueFull:
                            logger.warning("Time poll: queue full")
                    while len(self._seen) > 4096:
                        self._seen.popitem(last=False)
                await asyncio.sleep(2)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Time poll failed")
                await asyncio.sleep(3)

    def _ensure_ws_started(self) -> None:
        if self._ws_closing:
            return
        if self._ws_task is None or self._ws_task.done():
            import os as _os
            if _os.environ.get("TIME_POLL_USERS", "").strip():
                # Инстанс без WS-событий боту: приём через REST-поллинг.
                self._ws_task = asyncio.create_task(
                    self._poll_loop(), name="cunitar.time.poll")
            else:
                self._ws_task = asyncio.create_task(
                    self._ws_loop(), name="cunitar.time.ws")

    async def get_update(self) -> NormalizedUpdate | None:
        self._ensure_ws_started()
        try:
            return await asyncio.wait_for(self._events.get(), 0.25)
        except TimeoutError:
            return None

    async def close(self) -> None:
        self._ws_closing = True
        if self._ws_task is not None and not self._ws_task.done():
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
            self._ws_task = None
        await super().close()
