import asyncio
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import AsyncMock, patch

from bot.port_bindings import ConnectedStaffPorts, ConnectedStudentPorts
from bot.corporate_runtime import CorporateSession, normalize_for_dispatcher, run_corporate
from bot.main import create_dispatcher
from core.lists import ListService
from core.reports import ReportService
from db.database import init_db, connection
from db.repo_users import RepoUsers
from db.repo_specialists import SpecialistRepository
from db.repo_logs import RepoLogs
from messenger.adapters import NormalizedUpdate
from services.results import Codes


class ServiceBindings(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = str(self.root / "test.db")
        init_db(self.path)
        self.users = RepoUsers(self.path)
        self.admin = self.users.create("900", "admin", "Admin")
        self.ports = ConnectedStaffPorts(
            ListService(self.users, SpecialistRepository(self.path), RepoLogs(self.path), self.root / "uploads",
                        conn_factory=lambda: connection(self.path)),
            ReportService(conn_factory=lambda: connection(self.path), reports_dir=self.root / "reports"))

    def tearDown(self):
        self.temp.cleanup()

    def test_real_csv_import_and_rotation(self):
        content = b"full_name,course,stream,role,messenger_id\nAdmin,,,admin,900\nStudent,1,A,student,901\n"
        for _ in range(4):
            result = self.ports.import_lists(self.admin, "../../users.csv", content)
            self.assertEqual(result.code, Codes.UPLOAD_SUCCESS)
        self.assertEqual(self.users.get_by_messenger_id("901")["full_name"], "Student")
        self.assertEqual(len(list((self.root / "uploads").iterdir())), 3)

    def test_empty_and_invalid_csv_do_not_deactivate_existing_users(self):
        for content in (b"full_name,course,stream,role,messenger_id\n", b"bad headers\nvalue\n",
                        b"full_name,course,stream,role,messenger_id\nA,,,invalid,901\n"):
            self.assertEqual(self.ports.import_lists(self.admin, "users.csv", content).code, Codes.INVALID)
            self.assertTrue(self.users.get_by_messenger_id("900")["is_active"])

    def test_reports_use_real_database_and_generate_csv(self):
        for kind in ("attendance", "slot_load", "queue_length", "cancellations"):
            result = self.ports.build_report(self.admin, kind, "2030-01-01", "2030-12-31")
            self.assertEqual(result.code, Codes.OK)
            self.assertTrue(result.data["csv_path"].is_file())
        self.assertEqual(self.ports.build_report(self.admin, "__dict__", "2030-01-01", "2030-12-31").code, Codes.INVALID)

    def test_queue_uses_public_service_api(self):
        @dataclass
        class Row:
            id: int = 1
            slot_id: int = 2
            status: str = "waiting"
            position: int = 3
        from db.repo_ui import UIRepository
        repo = UIRepository(self.path)
        with patch("bot.port_bindings.WaitlistService.list_my", return_value=[Row()]) as query, \
                patch("bot.port_bindings.WaitlistService.my_position", return_value=3), \
                patch.object(repo, "slot_details", return_value={"start_at": "2030-01-01T10:00:00Z"}):
            self.assertEqual(ConnectedStudentPorts(repo).list_queue(17)[0]["position"], 3)
            query.assert_called_once_with(17)


class CorporateIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_start_routes_via_dispatcher_and_shuts_down(self):
        stop = asyncio.Event()
        adapter = type("Adapter", (), {})()
        adapter.send_message = AsyncMock(return_value=True)
        adapter.edit_message = AsyncMock(return_value=True)
        async def receive():
            stop.set()
            return NormalizedUpdate(user_id=7, message_id=10, text="/start")
        adapter.get_update = receive
        dp = create_dispatcher(adapter)
        with patch("services.user_service.UserService.get_by_messenger_id", return_value={"id": 1, "role": "student", "is_active": True}):
            await run_corporate(dp, adapter, stop=stop, poll_interval=.001)
        self.assertEqual(adapter.send_message.await_args.args[:2], (7, "Выберите действие:"))
        self.assertIsInstance(adapter.send_message.await_args.args[2], dict)
        await dp.storage.close()

    async def test_callback_and_bad_event_normalization(self):
        event = normalize_for_dispatcher(NormalizedUpdate(7, callback_data="menu:back", message_id=10), 4)
        self.assertEqual(event.callback_query.message.message_id, 10)
        self.assertEqual(event.callback_query.from_user.id, 7)
        with self.assertRaises(ValueError):
            normalize_for_dispatcher(NormalizedUpdate(0, text="/start"), 1)

    async def test_failed_corporate_send_is_not_reported_as_success(self):
        from aiogram import Bot
        from aiogram.methods import SendMessage
        adapter = type("Adapter", (), {"send_message": AsyncMock(return_value=False)})()
        bot = Bot("999999:corporate-local-transport", session=CorporateSession(adapter))
        with self.assertRaises(OSError):
            await bot(SendMessage(chat_id=7, text="hello"))
        await bot.session.close()


class ReportUiIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_report_period_validation_and_single_generation(self):
        from tests import test_week1 as support
        from services.results import Result
        # Переиспользуем транспортный fixture без запуска унаследованных тестов.
        fixture = support.WeekOne()
        await fixture.asyncSetUp()
        try:
            await fixture.dp.storage.close()
            ports = type("Ports", (), {})()
            ports.build_report = unittest.mock.Mock(return_value=Result(Codes.OK, {"summary": "Report ready", "csv_path": None}))
            fixture.dp = create_dispatcher(fixture.adapter, deps={"staff_ports": ports})
            await fixture.feed(2, "/start")
            await fixture.feed(2, callback="admin:reports")
            await fixture.feed(2, "slot_load invalid invalid")
            ports.build_report.assert_not_called()
            await fixture.feed(2, callback="admin:report:slot_load")
            await asyncio.gather(fixture.feed(2, "2030-01-01 2030-12-31"),
                                 fixture.feed(2, "2030-01-01 2030-12-31"))
            ports.build_report.assert_called_once()
            self.assertIn("Report ready", fixture.texts())
            self.assertIsNone(await fixture.state(2).get_state())
        finally:
            await fixture.asyncTearDown()
            # Fixture is used outside unittest's runner, so IsolatedAsyncioTestCase
            # cannot execute doCleanups() without its private asyncio runner.
            fixture.free_slots.stop()
