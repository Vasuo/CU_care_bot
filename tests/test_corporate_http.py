"""Реальный локальный HTTP-шлюз; внешние корпоративные стенды не используются."""
import asyncio
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from aiogram import Router, F
from bot.main import create_dispatcher
from bot.corporate_runtime import run_corporate
from messenger.adapters import CorporateAdapter


class CorporateHttp(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sent = []
        self.edits = []
        self.updates = []
        self.status = 200
        self.ok = True

        async def send(request):
            self.assertEqual(request.headers.get("Authorization"), "Bearer local-test")
            self.sent.append(await request.json())
            return web.json_response({"ok": self.ok}, status=self.status)

        async def edit(request):
            self.edits.append(await request.json())
            return web.json_response({"ok": True})

        async def updates(request):
            return web.json_response(self.updates.pop(0)) if self.updates else web.Response(status=204)

        app = web.Application()
        app.router.add_post("/api/messages/send", send)
        app.router.add_post("/api/messages/edit", edit)
        app.router.add_get("/api/updates", updates)
        self.server = TestServer(app)
        await self.server.start_server()
        self.adapter = CorporateAdapter(str(self.server.make_url("")).rstrip("/"), "local-test",
                                       update_mode="webhook", webhook_token="incoming-test", confirm_timeout=5)
        self.client = TestClient(TestServer(self.adapter.webhook_app()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.adapter.close()
        await self.client.close()
        await self.server.close()

    async def deliver(self, data, auth=True):
        headers = {"Authorization": "Bearer incoming-test"} if auth else {}
        response = await self.client.post("/corporate/events", json=data, headers=headers)
        return response.status

    async def wait_sent(self, count):
        async with asyncio.timeout(3):
            while len(self.sent) < count:
                await asyncio.sleep(.001)

    async def test_send_edit_failure_and_no_blind_retry(self):
        self.assertTrue(await self.adapter.send_message(7, "Hello"))
        self.assertTrue(await self.adapter.edit_message(7, 42, "Changed"))
        self.assertEqual(self.edits[-1]["message_id"], 42)
        self.ok = False
        self.assertFalse(await self.adapter.send_message(7, "Rejected"))
        self.status = 503
        self.assertFalse(await self.adapter.send_message(7, "Failure"))
        self.assertEqual(len(self.sent), 3)

    async def test_confirm_yes_no_foreign_duplicate_timeout_and_close(self):
        for choice, expected in (("yes", True), ("no", False)):
            count = len(self.sent) + 1
            task = asyncio.create_task(self.adapter.ask_confirm(7, "Confirm"))
            await self.wait_sent(count)
            token = self.adapter._confirmations[7][0]
            self.assertFalse(task.done())
            self.assertFalse(await self.adapter.ask_confirm(7, "Duplicate"))
            callback = f"confirm:{token}:{choice}"
            self.assertFalse(self.adapter.resolve(8, callback))
            data = {"event_id": choice, "user_id": 7, "message_id": 42, "callback_data": callback}
            self.assertEqual(await self.deliver(data), 200)
            self.assertEqual(await task, expected)
            self.assertEqual(await self.deliver(data), 200)
        self.adapter.confirm_timeout = .02
        self.assertFalse(await self.adapter.ask_confirm(7, "Timeout"))
        self.adapter.confirm_timeout = 10
        delivered = asyncio.Event()
        real_send = self.adapter.send_message

        async def send_and_signal(*args, **kwargs):
            result = await real_send(*args, **kwargs)
            delivered.set()
            return result

        with patch.object(self.adapter, "send_message", side_effect=send_and_signal):
            task = asyncio.create_task(self.adapter.ask_confirm(7, "Close"))
            await asyncio.wait_for(delivered.wait(), 3)
            await self.adapter.close()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(self.adapter._confirmations, {})

    async def test_webhook_auth_validation_dedup_and_overload(self):
        data = {"event_id": "one", "user_id": 7, "text": "/start"}
        self.assertEqual(await self.deliver(data, auth=False), 401)
        self.assertEqual(await self.deliver({**data, "user_id": True}), 400)
        self.assertEqual(await self.deliver({**data, "text": None, "callback_data": "menu:back"}), 400)
        self.assertEqual(await self.deliver({**data, "chat_id": 8}), 400)
        self.assertEqual(await self.deliver(data), 200)
        self.assertEqual(await self.deliver(data), 200)
        self.assertEqual((await self.adapter.get_update()).text, "/start")
        self.assertTrue(self.adapter._events.empty())
        self.adapter._events = asyncio.Queue(maxsize=1)
        self.assertEqual(await self.deliver({**data, "event_id": "two"}), 200)
        self.assertEqual(await self.deliver({**data, "event_id": "three"}), 503)
        await self.adapter.get_update()
        self.assertEqual(await self.deliver({**data, "event_id": "three"}), 200)

    async def test_poll_updates_validate_and_resolve_confirm(self):
        self.adapter.update_mode = "poll"
        self.updates = [{"user_id": 7, "text": "Hello"}, {"user_id": "bad", "text": "Bad"}]
        self.assertEqual((await self.adapter.get_update()).user_id, 7)
        self.assertIsNone(await self.adapter.get_update())
        task = asyncio.create_task(self.adapter.ask_confirm(7, "Confirm"))
        await self.wait_sent(1)
        token = self.adapter._confirmations[7][0]
        self.updates = [{"user_id": 7, "message_id": 42, "callback_data": f"confirm:{token}:yes"}]
        self.assertIsNone(await self.adapter.get_update())
        self.assertTrue(await task)

    async def test_webhook_through_dispatcher_real_answer(self):
        dp = create_dispatcher(self.adapter)
        stop = asyncio.Event()
        with patch.dict("os.environ", {"CORP_LISTEN_PORT": "0"}), patch(
                "services.user_service.UserService.get_by_messenger_id",
                return_value={"id": 1, "role": "student", "is_active": True}):
            task = asyncio.create_task(run_corporate(dp, self.adapter, stop=stop, poll_interval=.001))
            try:
                self.assertEqual(await self.deliver({"event_id": "start", "user_id": 7, "text": "/start"}), 200)
                await self.wait_sent(1)
                self.assertIn("Выберите действие", self.sent[0]["text"])
            finally:
                stop.set()
                await asyncio.wait_for(task, 3)
                await dp.storage.close()

    async def test_poll_loop_keeps_receiving_while_handler_waits_confirmation(self):
        self.adapter.update_mode = "poll"
        self.adapter.confirm_timeout = 2
        router = Router()
        result = []
        stop = asyncio.Event()

        @router.message(F.text == "Confirm")
        async def handler(message):
            result.append(await self.adapter.ask_confirm(message.from_user.id, "Question"))
            stop.set()

        # Отдельный handler для проверки ожидания внутри Dispatcher, без бизнес-подмен.
        from aiogram import Dispatcher
        dp = Dispatcher()
        dp.include_router(router)
        self.updates = [{"user_id": 7, "text": "Confirm"}]
        task = asyncio.create_task(run_corporate(dp, self.adapter, stop=stop, poll_interval=.001))
        try:
            await self.wait_sent(1)
            token = self.adapter._confirmations[7][0]
            self.updates.append({"user_id": 7, "message_id": 42, "callback_data": f"confirm:{token}:yes"})
            await asyncio.wait_for(task, 3)
            self.assertEqual(result, [True])
        finally:
            stop.set()
            if not task.done():
                await task
            await dp.storage.close()
