"""Тесты нативного адаптера корпоративного мессенджера Time (API v4)."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import aiohttp
from aiohttp import web

from bot.corporate_runtime import run_corporate
import importlib
from db.database import Database, init_db
from messenger.keyboards import keyboards
from messenger.time_adapter import TimeAdapter, time_user_id_to_int
from services import settings as settings_module

bot_main = importlib.import_module("bot.main")


class TimeAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot_uid = "botuser0000000000000000001"
        self.token = "time-bot-secret"
        self.webhook_token = "time-action-secret"
        self.calls: list[tuple[str, str, dict]] = []
        self.files: dict[str, bytes] = {}
        self.ws_clients: list[web.WebSocketResponse] = []
        self.ws_authed = asyncio.Event()
        self.post_seq = 0
        self.post_event = asyncio.Event()

        def _check_auth(request: web.Request) -> None:
            if request.headers.get("Authorization") != f"Bearer {self.token}":
                raise web.HTTPUnauthorized()

        async def users_me(request: web.Request) -> web.Response:
            _check_auth(request)
            self.calls.append(("GET", "/api/v4/users/me", {}))
            return web.json_response({"id": self.bot_uid, "username": "cu_care_bot"})

        async def channels_direct(request: web.Request) -> web.Response:
            _check_auth(request)
            body = await request.json()
            self.calls.append(("POST", "/api/v4/channels/direct", {"members": body}))
            return web.json_response({"id": f"dm_{body[1]}", "type": "D"})

        async def create_post(request: web.Request) -> web.Response:
            _check_auth(request)
            body = await request.json()
            self.post_seq += 1
            pid = f"post_{self.post_seq}"
            self.calls.append(("POST", "/api/v4/posts", {"id": pid, **body}))
            self.post_event.set()
            return web.json_response({"id": pid, **body}, status=201)

        async def patch_post(request: web.Request) -> web.Response:
            _check_auth(request)
            pid = request.match_info["post_id"]
            body = await request.json()
            self.calls.append(("PUT", f"/api/v4/posts/{pid}/patch", body))
            return web.json_response({"id": pid, **body})

        async def upload_file(request: web.Request) -> web.Response:
            _check_auth(request)
            reader = await request.multipart()
            channel_id = ""
            content = b""
            filename = "file.csv"
            async for part in reader:
                if part.name == "channel_id":
                    channel_id = await part.text()
                elif part.name == "files":
                    filename = part.filename or filename
                    content = await part.read()
            fid = f"file_{len(self.files) + 1}"
            self.files[fid] = content
            self.calls.append(("POST", "/api/v4/files", {"id": fid, "channel_id": channel_id, "filename": filename}))
            return web.json_response({"file_infos": [{"id": fid, "name": filename}]}, status=201)

        async def download_file(request: web.Request) -> web.Response:
            _check_auth(request)
            fid = request.match_info["file_id"]
            if fid not in self.files:
                raise web.HTTPNotFound()
            return web.Response(body=self.files[fid], content_type="application/octet-stream")

        async def websocket_handler(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            self.ws_clients.append(ws)
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    data = json.loads(msg.data)
                    if data.get("action") == "authentication_challenge":
                        if data.get("data", {}).get("token") == self.token:
                            await ws.send_json({"status": "OK", "seq_reply": data.get("seq", 1)})
                            await ws.send_json({"event": "hello", "data": {"server_version": "time-v4"}})
                            self.ws_authed.set()
                        else:
                            await ws.close()
            return ws

        app = web.Application()
        app.router.add_get("/api/v4/users/me", users_me)
        app.router.add_post("/api/v4/channels/direct", channels_direct)
        app.router.add_post("/api/v4/posts", create_post)
        app.router.add_put("/api/v4/posts/{post_id}/patch", patch_post)
        app.router.add_post("/api/v4/files", upload_file)
        app.router.add_get("/api/v4/files/{file_id}", download_file)
        app.router.add_get("/api/v4/websocket", websocket_handler)

        self.runner = web.AppRunner(app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        port = self.site._server.sockets[0].getsockname()[1]
        self.base_url = f"http://127.0.0.1:{port}"

    async def asyncTearDown(self):
        for ws in list(self.ws_clients):
            if not ws.closed:
                await ws.close()
        await self.runner.cleanup()

    def test_id_mapping_numeric_and_string(self):
        self.assertEqual(time_user_id_to_int("5232862031"), 5232862031)
        a = time_user_id_to_int("u1a2b3c4d5e6f7g8h9i0j1k2l3")
        b = time_user_id_to_int("u1a2b3c4d5e6f7g8h9i0j1k2l3")
        self.assertEqual(a, b)
        self.assertGreater(a, 0)
        self.assertLess(a, 1 << 53)
        with self.assertRaises(ValueError):
            time_user_id_to_int("")

    async def test_rest_send_edit_clear_buttons_and_files(self):
        adapter = TimeAdapter(
            corp_url=self.base_url,
            corp_token=self.token,
            webhook_token=self.webhook_token,
            action_url="http://127.0.0.1:9999/time/action",
            update_mode="webhook",
        )
        try:
            uid = adapter.register_user("u_student_alpha_0000000001")
            msg_id = await adapter.send_post(uid, "Меню", keyboards.main_menu("student"))
            self.assertIsInstance(msg_id, int)
            post_call = next(c for c in self.calls if c[1] == "/api/v4/posts")
            actions = post_call[2]["props"]["attachments"][0]["actions"]
            self.assertEqual(len(actions), 3)
            self.assertEqual(actions[0]["integration"]["url"], "http://127.0.0.1:9999/time/action")
            self.assertEqual(actions[0]["integration"]["context"]["token"], self.webhook_token)

            self.assertTrue(await adapter.edit_message(uid, msg_id, "Обновлено", None))
            await adapter.clear_buttons(uid, msg_id)
            patch_calls = [c for c in self.calls if c[1].endswith("/patch")]
            self.assertEqual(len(patch_calls), 2)
            self.assertEqual(patch_calls[1][2], {"props": {"attachments": []}})

            doc_msg = await adapter.send_document(uid, "report.csv", b"col1,col2\n1,2\n", "Отчёт")
            self.assertIsInstance(doc_msg, int)
            file_call = next(c for c in self.calls if c[1] == "/api/v4/files")
            downloaded = await adapter.download_file(file_call[2]["id"])
            self.assertEqual(downloaded, b"col1,col2\n1,2\n")
        finally:
            await adapter.close()

    async def test_action_webhook_auth_owner_and_confirm_yes_no(self):
        adapter = TimeAdapter(
            corp_url=self.base_url,
            corp_token=self.token,
            webhook_token=self.webhook_token,
            update_mode="webhook",
            confirm_timeout=3,
        )
        action_runner = web.AppRunner(adapter.webhook_app())
        await action_runner.setup()
        action_site = web.TCPSite(action_runner, "127.0.0.1", 0)
        await action_site.start()
        action_port = action_site._server.sockets[0].getsockname()[1]
        action_url = f"http://127.0.0.1:{action_port}/time/action"
        adapter.action_url = action_url

        try:
            uid = adapter.register_user("5232862031")
            async with aiohttp.ClientSession() as client:
                # 401 при неверном токене
                async with client.post(action_url, json={"user_id": "5232862031", "context": {"ticket": "x", "token": "bad"}}) as r:
                    self.assertEqual(r.status, 401)

                # ask_confirm -> Да (True)
                self.post_event.clear()
                confirm_task = asyncio.create_task(adapter.ask_confirm(uid, "Подтвердить?"))
                await asyncio.wait_for(self.post_event.wait(), 2)
                post_call = [c for c in self.calls if c[1] == "/api/v4/posts"][-1]
                yes_ctx = post_call[2]["props"]["attachments"][0]["actions"][0]["integration"]["context"]

                # чужой пользователь -> 403
                async with client.post(action_url, json={"user_id": "9999999999", "context": yes_ctx}) as r:
                    self.assertEqual(r.status, 403)

                # владелец -> True
                async with client.post(action_url, json={"user_id": "5232862031", "context": yes_ctx}) as r:
                    self.assertEqual(r.status, 200)
                    body = await r.json()
                    self.assertEqual(body.get("ephemeral_text"), "Ответ принят")
                self.assertTrue(await confirm_task)

                # ask_confirm -> Нет (False)
                self.post_event.clear()
                confirm_no = asyncio.create_task(adapter.ask_confirm(uid, "Подтвердить 2?"))
                await asyncio.wait_for(self.post_event.wait(), 2)
                post_call2 = [c for c in self.calls if c[1] == "/api/v4/posts"][-1]
                no_ctx = post_call2[2]["props"]["attachments"][0]["actions"][1]["integration"]["context"]
                async with client.post(action_url, json={"user_id": "5232862031", "context": no_ctx}) as r:
                    self.assertEqual(r.status, 200)
                self.assertFalse(await confirm_no)
        finally:
            await action_runner.cleanup()
            await adapter.close()

    async def test_ws_receives_dm_ignores_groups_and_bot_posts(self):
        adapter = TimeAdapter(
            corp_url=self.base_url,
            corp_token=self.token,
            webhook_token=self.webhook_token,
            update_mode="ws",
            ws_reconnect_delay=0.1,
        )
        try:
            # Запускаем WS через первый get_update()
            self.assertIsNone(await adapter.get_update())
            await asyncio.wait_for(self.ws_authed.wait(), 2)
            ws = self.ws_clients[-1]

            # 1) Публичный канал -> игнорируется
            await ws.send_json({
                "event": "posted",
                "data": {
                    "channel_type": "O",
                    "post": json.dumps({"id": "p_pub", "user_id": "u_other", "channel_id": "ch_pub", "message": "/start"}),
                },
            })
            # 2) Сообщение самого бота -> игнорируется
            await ws.send_json({
                "event": "posted",
                "data": {
                    "channel_type": "D",
                    "post": json.dumps({"id": "p_bot", "user_id": self.bot_uid, "channel_id": "dm_1", "message": "echo"}),
                },
            })
            # 3) Личное сообщение студента -> принимается
            await ws.send_json({
                "event": "posted",
                "data": {
                    "channel_type": "D",
                    "post": json.dumps({"id": "p_dm1", "user_id": "u_time_student_001", "channel_id": "dm_s1", "message": "/start"}),
                },
            })
            # 4) Дубликат того же post_id -> игнорируется
            await ws.send_json({
                "event": "posted",
                "data": {
                    "channel_type": "D",
                    "post": json.dumps({"id": "p_dm1", "user_id": "u_time_student_001", "channel_id": "dm_s1", "message": "/start"}),
                },
            })

            upd = await asyncio.wait_for(adapter.get_update(), 2)
            self.assertIsNotNone(upd)
            self.assertEqual(upd.user_id, time_user_id_to_int("u_time_student_001"))
            self.assertEqual(upd.text, "/start")
            self.assertIsNone(await adapter.get_update())
        finally:
            await adapter.close()

    async def test_end_to_end_time_ws_and_buttons_booking_sqlite(self):
        with tempfile.TemporaryDirectory(prefix="cu-time-e2e-") as tmp:
            db_path = str(Path(tmp) / "time.db")
            init_db(db_path)
            db = Database(db_path)
            raw_student = "time_student_e2e_000000001"
            student_mid = time_user_id_to_int(raw_student)
            start_dt = (datetime.now(timezone.utc) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
            end_dt = start_dt + timedelta(hours=1)
            db.execute(
                "INSERT INTO users(id, messenger_id, role, full_name, active) VALUES (1, ?, 'student', 'Студент Time', 1)",
                (str(student_mid),),
            )
            db.execute(
                "INSERT INTO users(id, messenger_id, role, full_name, active) VALUES (2, '824619618', 'specialist', 'Психолог Time', 1)"
            )
            db.execute("INSERT INTO specialists(id, user_id, type) VALUES (1, 2, 'psychologist')")
            db.execute(
                "INSERT INTO slots(id, specialist_id, start_at, end_at, status) VALUES (1, 1, ?, ?, 'free')",
                (start_dt.isoformat(), end_dt.isoformat()),
            )
            db.close()

            cfg = type("Cfg", (), {
                "DB_PATH": db_path, "TZ": "Europe/Moscow", "ADMIN_SEED_IDS": [],
                "OFFER_TIMEOUT_MIN": 30, "REMIND_HOUR": 10, "CLOSE_BEFORE_MIN": 60,
                "CONFIRM_WINDOW_MIN": 120, "BOT_TOKEN": "corporate-local",
            })()
            # Используем отдельный свободный порт для action webhook
            import socket
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                action_port = sock.getsockname()[1]
            action_url = f"http://127.0.0.1:{action_port}/time/action"

            adapter = TimeAdapter(
                corp_url=self.base_url,
                corp_token=self.token,
                webhook_token=self.webhook_token,
                action_url=action_url,
                update_mode="ws",
                ws_reconnect_delay=0.1,
            )
            stop = asyncio.Event()
            with patch.object(bot_main, "config", cfg), patch.dict(
                os.environ, {"CORP_LISTEN_HOST": "127.0.0.1", "CORP_LISTEN_PORT": str(action_port)}
            ):
                deps = bot_main._init_services(adapter)
                dp = bot_main.create_dispatcher(adapter, deps=deps, staff_ports=deps["staff_ports"])
                completed: asyncio.Queue[bool] = asyncio.Queue()

                async def track(handler, event, data):
                    try:
                        return await handler(event, data)
                    finally:
                        completed.put_nowait(True)

                dp.message.outer_middleware(track)
                dp.callback_query.outer_middleware(track)
                run_task = asyncio.create_task(run_corporate(dp, adapter, stop=stop, poll_interval=0.02))
                try:
                    await asyncio.wait_for(self.ws_authed.wait(), 3)
                    ws = self.ws_clients[-1]

                    # 1. /start через WebSocket -> меню
                    await ws.send_json({
                        "event": "posted",
                        "data": {
                            "channel_type": "D",
                            "post": json.dumps({"id": "e2e_start", "user_id": raw_student, "channel_id": "dm_e2e", "message": "/start"}),
                        },
                    })
                    await asyncio.wait_for(completed.get(), 5)

                    async with aiohttp.ClientSession() as client:
                        async def click_by_key(key: str) -> None:
                            ticket = next(
                                t for t, val in reversed(adapter._tickets.items())
                                if (val[1] == key or val[2] == key) and val[3]
                            )
                            local_mid = adapter._tickets[ticket][3]
                            post_id = adapter._local_to_post[local_mid]
                            async with client.post(
                                action_url,
                                json={
                                    "user_id": raw_student,
                                    "channel_id": "dm_e2e",
                                    "post_id": post_id,
                                    "context": {"ticket": ticket, "token": self.webhook_token},
                                },
                            ) as resp:
                                self.assertEqual(resp.status, 200)
                            await asyncio.wait_for(completed.get(), 5)

                        # 2. Записаться -> Пропустить -> Показать время -> слот -> Без комментария
                        await click_by_key("Записаться")
                        await click_by_key("action:skip_test")
                        await click_by_key("filter:apply")
                        await click_by_key("slot:select:1")
                        skip_comment_cb = next(
                            val[1] for val in reversed(adapter._tickets.values())
                            if val[1] and str(val[1]).startswith("comment:skip:")
                        )
                        await click_by_key(skip_comment_cb)

                    # Проверяем БД: бронь создана, слот занят, уведомление отправлено
                    check_db = Database(db_path)
                    booking = check_db.fetchone("SELECT student_id, slot_id, status FROM bookings WHERE slot_id=1")
                    slot = check_db.fetchone("SELECT status FROM slots WHERE id=1")
                    check_db.close()
                    self.assertIsNotNone(booking)
                    self.assertEqual(booking["status"], "booked")
                    self.assertEqual(slot["status"], "booked")
                    self.assertTrue(any("Вы записаны" in c[2].get("message", "") for c in self.calls if c[1] == "/api/v4/posts"))
                    # Проверяем, что старые кнопки снимались/обновлялись через PUT /api/v4/posts/{id}/patch
                    self.assertTrue(any(c[1].endswith("/patch") for c in self.calls))
                finally:
                    stop.set()
                    await run_task
                    await dp.storage.close()
                    await adapter.close()
                    deps["database"].close()

    def test_create_adapter_time_protocol(self):
        env = {
            "CORP_PROTOCOL": "time",
            "CORP_URL": self.base_url,
            "CORP_TOKEN": self.token,
            "CORP_WEBHOOK_TOKEN": self.webhook_token,
            "TIME_ACTION_URL": "https://bot.example/time/action",
        }
        with patch.object(settings_module, "MESSENGER", "corporate"), \
             patch.object(settings_module, "CORP_URL", self.base_url), \
             patch.object(settings_module, "CORP_TOKEN", self.token), \
             patch.dict(os.environ, env, clear=False):
            adapter = bot_main.create_adapter()
            self.assertIsInstance(adapter, TimeAdapter)
            self.assertEqual(adapter.update_mode, "ws")
            self.assertEqual(adapter.action_url, "https://bot.example/time/action")
