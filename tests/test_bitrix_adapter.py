"""Официальные REST/event форматы imbot.v2 на локальном HTTP-стенде."""
import asyncio
import unittest
from unittest.mock import patch

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from messenger.bitrix_adapter import BitrixAdapter
from bot.main import create_dispatcher
from bot.corporate_runtime import run_corporate
from messenger.keyboards import keyboards
from tests import test_real_ports as support


def event(user=1, text="/start", mid=100, ticket=None):
    data = {"bot": {"id": "42"}, "user": {"id": str(user), "bot": "0"},
            "chat": {"type": "private", "dialogId": str(user)},
            "message": {"id": str(mid), "authorId": str(user), "text": text}}
    if ticket:
        data["command"] = {"command": "cu_action", "params": ticket, "context": "keyboard"}
    return {"event": "ONIMBOTV2COMMANDADD" if ticket else "ONIMBOTV2MESSAGEADD",
            "auth": {"application_token": "incoming"}, "data": data}


def form(data, prefix=""):
    out = {}
    for key, value in data.items():
        name = f"{prefix}[{key}]" if prefix else key
        if isinstance(value, dict):
            out.update(form(value, name))
        else:
            out[name] = str(value)
    return out


class Bitrix(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await support.RealPorts.asyncSetUp(self)
        self.calls = []
        self.outgoing = []
        self.events = []
        self.reject = False

        async def api(request):
            body = await request.json()
            self.calls.append((request.match_info["method"], body))
            self.assertEqual(body["auth"], "access")
            self.assertEqual(body["botId"], 42)
            if self.reject:
                return web.json_response({"error": "ACCESS_DENIED"})
            if request.match_info["method"] == "imbot.v2.Chat.Message.send":
                self.outgoing.append(body)
                return web.json_response({"result": {"id": 1000 + len(self.outgoing)}})
            if request.match_info["method"] == "imbot.v2.Event.get":
                return web.json_response({"result": {"events": self.events, "nextOffset": 123}})
            return web.json_response({"result": {"result": True}})

        app = web.Application()
        app.router.add_post("/rest/{method}", api)
        self.server = TestServer(app)
        await self.server.start_server()
        self.corp = BitrixAdapter(str(self.server.make_url("/rest")), "access", bot_id=42,
                                 update_mode="webhook", webhook_token="incoming", confirm_timeout=5)
        self.client = TestClient(TestServer(self.corp.webhook_app()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.corp.close()
        await self.client.close()
        await self.server.close()
        await support.RealPorts.asyncTearDown(self)

    slot = support.RealPorts.slot

    async def test_native_send_edit_keyboard_errors_and_retry(self):
        self.assertTrue(await self.corp.send_message(1, "Hello", keyboards.comment_keyboard("12345678")))
        method, body = self.calls[-1]
        self.assertEqual(method, "imbot.v2.Chat.Message.send")
        self.assertEqual(body["dialogId"], "1")
        button = body["fields"]["keyboard"]["BUTTONS"][0]
        self.assertEqual(button["COMMAND"], "cu_action")
        normalized = self.corp.normalize_bitrix(event(ticket=button["COMMAND_PARAMS"]))
        self.assertEqual(normalized.callback_data, "comment:skip:12345678")
        self.assertEqual(normalized.message_id, 1001)
        self.assertTrue(await self.corp.edit_message(1, 1001, "Changed"))
        self.assertFalse(await self.corp.edit_message(2, 1001, "Foreign"))
        self.reject = True
        self.assertFalse(await self.corp.send_message(1, "Denied"))
        self.reject = False
        real = self.corp._get_session
        calls = 0

        async def flaky():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise aiohttp.ClientConnectionError()
            return await real()

        with patch.object(self.corp, "_get_session", side_effect=flaky):
            self.assertTrue(await self.corp.send_message(1, "Retry"))
        self.assertEqual(calls, 2)

    async def test_webhook_native_form_auth_bot_private_validation(self):
        payload = event()
        response = await self.client.post("/corp/webhook", data=form(payload))
        self.assertEqual(response.status, 200)
        received = await self.corp.get_update()
        self.assertEqual((received.user_id, received.text), (1, "/start"))
        await self.client.post("/corp/webhook", data=form(payload))
        self.assertTrue(self.corp._events.empty())
        payload["auth"]["application_token"] = "wrong"
        response = await self.client.post("/corp/webhook", data=form(payload))
        self.assertEqual(response.status, 401)
        payload = event()
        payload["data"]["bot"]["id"] = "43"
        response = await self.client.post("/corp/webhook", data=form(payload))
        self.assertEqual(response.status, 400)
        payload = event()
        payload["data"]["chat"]["type"] = "chat"
        response = await self.client.post("/corp/webhook", data=form(payload))
        self.assertEqual(response.status, 200)
        self.assertTrue(self.corp._events.empty())

    async def test_poll_maps_batch_and_advances_offset(self):
        payload = event()
        self.events = [{"eventId": 122, "type": payload["event"], "data": payload["data"]}]
        self.corp.update_mode = "poll"
        received = await self.corp.get_update()
        self.assertEqual(received.text, "/start")
        self.assertEqual(self.corp.offset, 123)
        self.events = []
        self.assertIsNone(await self.corp.get_update())
        self.assertEqual(self.calls[-1][1]["offset"], 123)

    async def test_confirm_native_keyboard_yes_no(self):
        for index, result in ((0, True), (1, False)):
            task = asyncio.create_task(self.corp.ask_confirm(1, "Confirm"))
            async with asyncio.timeout(3):
                while not self.corp._confirmations.get(1) or not self.outgoing or self.outgoing[-1]["fields"]["message"] != "Confirm":
                    await asyncio.sleep(.001)
            # Дождаться привязки билета к настоящему ID ответа API.
            async with asyncio.timeout(3):
                while not all(t[3] for t in self.corp.tickets.values()):
                    await asyncio.sleep(.001)
            buttons = self.outgoing[-1]["fields"]["keyboard"]["BUTTONS"]
            ticket = buttons[index]["COMMAND_PARAMS"]
            response = await self.client.post("/corp/webhook", data=form(event(ticket=ticket)))
            self.assertEqual(response.status, 200)
            self.assertEqual(await asyncio.wait_for(task, 3), result)
            self.outgoing.clear()

    async def test_booking_end_to_end_bitrix_webhook_dispatcher_sqlite(self):
        slot = self.slot()
        await self.dp.storage.close()
        self.dp = create_dispatcher(self.corp, student_ports=self.ports, staff_ports=self.staff)
        stop = asyncio.Event()
        count = 0
        completed = asyncio.Queue()

        async def track(handler, update, data):
            try:
                return await handler(update, data)
            finally:
                completed.put_nowait(True)

        self.dp.update.outer_middleware(track)

        async def deliver(text=None, callback=None):
            nonlocal count
            count += 1
            if callback:
                ticket = next(key for key, value in reversed(self.corp.tickets.items())
                              if (value[1] == callback or value[2] == callback) and value[3])
                data = event(mid=count, ticket=ticket)
            else:
                data = event(text=text, mid=count)
            response = await self.client.post("/corp/webhook", data=form(data))
            self.assertEqual(response.status, 200)
            await asyncio.wait_for(completed.get(), 5)

        with patch.dict("os.environ", {"CORP_LISTEN_PORT": "0"}):
            task = asyncio.create_task(run_corporate(self.dp, self.corp, stop=stop, poll_interval=.001))
            try:
                await deliver(text="/start")
                await deliver(callback="Записаться")
                await deliver(callback="action:skip_test")
                await deliver(callback="filter:apply")
                await deliver(callback=f"slot:select:{slot}")
                current = next(value[1] for value in reversed(self.corp.tickets.values()) if value[1] and value[1].startswith("comment:skip:"))
                await deliver(callback=current)
            finally:
                stop.set()
                await asyncio.wait_for(task, 3)
        rows = self.bookings.list_active_by_slot(slot)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["student_id"], self.student)
        self.assertTrue(any("Вы записаны:" in body["fields"]["message"] for body in self.outgoing))


class CorporateConfiguration(unittest.TestCase):
    def test_missing_corporate_configuration_has_no_traceback(self):
        import importlib
        from services import settings
        entry = importlib.import_module("bot.main")
        with patch.object(settings, "MESSENGER", "corporate"), patch.object(settings, "CORP_URL", ""), \
                patch.object(settings, "CORP_TOKEN", ""), patch.dict("os.environ", {
                    "CORP_PROTOCOL": "gateway", "CORP_URL": "", "CORP_TOKEN": ""}):
            with self.assertLogs("cunitar.main", level="ERROR") as captured:
                self.assertEqual(asyncio.run(entry.main()), 1)
        self.assertIn("CORP_URL", " ".join(captured.output))
        self.assertNotIn("Traceback", " ".join(captured.output))

    def test_settings_optional_corporate_fields_and_token(self):
        from services.settings import _build
        with patch.dict("os.environ", {"MESSENGER": "corporate", "CORP_URL": "https://example/rest",
                                       "CORP_TOKEN": "access", "DB_PATH": ":memory:"}):
            with patch.dict("os.environ"):
                import os
                os.environ.pop("BOT_TOKEN", None)
                config = _build()
        self.assertEqual(config.CORP_TOKEN, "access")
        self.assertEqual(config.BOT_TOKEN, "corporate-local")
