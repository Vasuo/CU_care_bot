"""Real repositories, services and ports; no business-service patches.

Use a temporary SQLite file: current repositories open separate connections by
db_path, so Database(':memory:') would give each repository a different database.
Changing the team's connection API is outside Vova's scope.
"""
import unittest
import socket

from services.booking_service import BookingService
from services.results import Codes
from services.slot_service import SlotService
from services.waitlist_service import WaitlistService
from tests import test_real_ports as support


class IntegrationBooking(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = support.RealPorts.asyncSetUp
    asyncTearDown = support.RealPorts.asyncTearDown
    slot = support.RealPorts.slot
    feed = support.RealPorts.feed
    state = support.RealPorts.state
    texts = support.RealPorts.texts

    async def test_skip_book_history_queue_cancel_and_offer(self):
        # Explicit dependency, not a fake questionnaire replacing Kirill's work.
        with self.assertRaises(NotImplementedError):
            self.ports.start_test(self.student)
        self.assertEqual(self.ports.skip_test(self.student, None).code, Codes.TEST_SKIPPED)
        slot_id = self.slot()
        rows = SlotService.list_free(specialist_id=self.sid)
        self.assertEqual([r["id"] for r in rows], [slot_id])
        result = BookingService.book(self.student, slot_id, "integration")
        self.assertEqual(result.code, Codes.BOOKED)
        bid = result.data["booking_id"]
        self.assertEqual(self.slots.get(slot_id)["status"], "booked")
        self.assertEqual(self.bookings.get_by_id(bid)["student_id"], self.student)
        self.assertEqual(self.ports.list_bookings(self.student)[0]["id"], bid)
        self.assertEqual(BookingService.book(self.student, slot_id).code, Codes.DUPLICATE)
        self.assertEqual(WaitlistService.join(slot_id, 1).code, Codes.WAITLIST_JOINED)
        queue = self.ports.list_queue(1)
        self.assertEqual((queue[0]["slot_id"], queue[0]["position"]), (slot_id, 1))
        self.assertEqual(WaitlistService.leave(slot_id, 1).code, Codes.WAITLIST_LEFT)
        self.assertEqual(self.ports.list_queue(1), [])
        self.assertEqual(WaitlistService.join(slot_id, 1).code, Codes.WAITLIST_JOINED)
        self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.OK)
        self.assertEqual(self.ports.list_bookings(self.student)[0]["status"], "cancelled")
        self.assertEqual(self.slots.get(slot_id)["status"], "free")
        self.assertEqual(WaitlistService.offer_next(slot_id).code, Codes.OK)
        self.assertEqual(self.ports.list_queue(1)[0]["status"], "offered")

    async def test_bootstrap_admin_provider_is_wired(self):
        from dataclasses import replace
        from unittest.mock import patch
        from bot.main import _init_services
        from services.settings import settings
        with patch("bot.main.config", replace(settings, DB_PATH=self.path)):
            deps = _init_services(self.adapter)
        try:
            rows = deps["staff_ports"].list_admins(self.admin)
            self.assertIn(self.admin, [r["id"] for r in rows])
            self.assertIs(deps["staff_ports"].list_service, deps["list_service"])
            self.assertIs(deps["staff_ports"].report_service, deps["report_service"])
            await self.dp.storage.close()
            from bot.main import create_dispatcher
            self.dp = create_dispatcher(self.adapter, deps=deps)
            await self.feed(2, "/start")
            await self.feed(2, "/admins")
            self.assertTrue(any("Admin" in (text or "") for text in self.texts()))
        finally:
            deps["database"].close()

    async def test_corporate_main_with_real_http_adapter(self):
        import asyncio
        from dataclasses import replace
        from unittest.mock import patch
        from aiohttp import web
        import importlib
        entry = importlib.import_module("bot.main")
        from bot.corporate_runtime import run_corporate
        from services.settings import settings

        stop = asyncio.Event()
        sent = []
        events = [{"user_id": 1, "text": "/start", "message_id": 7}]

        async def updates(request):
            return web.json_response(events.pop(0) if events else None)

        async def send(request):
            sent.append(await request.json())
            stop.set()
            return web.json_response({"ok": True})

        app = web.Application()
        app.router.add_get("/api/updates", updates)
        app.router.add_post("/api/messages/send", send)
        runner = web.AppRunner(app)
        await runner.setup()
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        site = web.SockSite(runner, server)
        await site.start()

        async def run_until_delivered(dp, adapter):
            await asyncio.wait_for(run_corporate(dp, adapter, stop=stop, poll_interval=.001), 5)

        try:
            with patch.object(entry.settings, "MESSENGER", "corporate"), \
                    patch("bot.main.config", replace(settings, DB_PATH=self.path)), \
                    patch.dict("os.environ", {"CORP_URL": f"http://127.0.0.1:{port}", "CORP_TOKEN": "local-test"}), \
                    patch("bot.corporate_runtime.run_corporate", side_effect=run_until_delivered), \
                    self.assertLogs("bot.corporate_runtime", level="INFO") as logs:
                self.assertEqual(await entry.main(), 0)
            self.assertIn("corporate adapter started", "\n".join(logs.output))
            self.assertEqual(sent[0]["user_id"], 1)
            self.assertIn("Выберите действие", sent[0]["text"])
        finally:
            await runner.cleanup()
