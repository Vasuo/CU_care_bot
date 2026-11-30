"""Dispatcher + production ports + actual SQLite; only Telegram HTTP is mocked."""
import asyncio
import gc
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.types import User
from bot.main import create_dispatcher, _init_services
from bot.port_bindings import ConnectedStudentPorts, ConnectedStaffPorts
from db.database import init_db
from db.repo_bookings import RepoBookings
from db.repo_slots import RepoSlots
from db.repo_specialists import SpecialistRepository
from db.repo_ui import UIRepository
from db.repo_users import RepoUsers
from db.repo_waitlist import RepoWaitlist
from messenger.adapters import TelegramAdapter
from services.booking_service import BookingService
from services.results import Codes
from services.slot_service import SlotService
from services.user_service import UserService
from services.waitlist_service import WaitlistService
from tests import test_week1 as support


class RealPorts(unittest.IsolatedAsyncioTestCase):
    feed = support.WeekOne.feed
    state = support.WeekOne.state
    texts = support.WeekOne.texts

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Team repositories using sqlite's context manager leave connection
        # finalization to GC; collect after singleton restoration on Windows.
        self.addCleanup(gc.collect)
        self.path = str(Path(self.temp.name) / "ui.db")
        init_db(self.path)
        self.users = RepoUsers(self.path)
        self.users.create("999", "student", "Other")
        self.student = self.users.create("1", "student", "Vova")
        self.admin = self.users.create("2", "admin", "Admin")
        self.specialist_user = self.users.create("3", "specialist", "Mentor Name")
        self.specialists = SpecialistRepository(self.path)
        self.sid = self.specialists.create(self.specialist_user, "mentor")
        self.slots = RepoSlots(self.path)
        self.bookings = RepoBookings(self.path)
        self.ui = UIRepository(self.path)
        # Restore singleton dependencies after each test, without replacing their methods.
        for cls, attrs in (
            (UserService, ("_db", "_repo")), (BookingService, ("_instance",)),
            (SlotService, ("_repo_slots", "_repo_bookings", "_domain")),
            (WaitlistService, ("_service",)),
        ):
            for attr in attrs:
                self.addCleanup(setattr, cls, attr, getattr(cls, attr))
        UserService.init(self.path)
        BookingService.init(self.slots, self.bookings)
        SlotService.init(self.slots, self.bookings, repo_users=self.users)
        WaitlistService.init(self.slots, RepoWaitlist(self.path), repo_bookings=self.bookings)
        self.ports = ConnectedStudentPorts(self.ui, self.bookings, tz="Europe/Moscow")
        self.staff = ConnectedStaffPorts(None, None, specialists=self.specialists, slots=self.slots)
        self.bot = Bot(support.TOKEN)
        self.bot._me = User(id=self.bot.id, is_bot=True, first_name="Bot", username="care_bot")
        self.bot.session.make_request = AsyncMock(return_value=True)
        self.adapter = TelegramAdapter(support.TOKEN, bot=self.bot)
        self.dp = create_dispatcher(self.adapter, student_ports=self.ports, staff_ports=self.staff)
        self.counter = 0

    async def asyncTearDown(self):
        await self.dp.storage.close()
        await self.adapter.close()

    def slot(self, day=1, status="free", specialist_id=None):
        return self.slots.create(specialist_id or self.sid,
            f"2035-12-{day:02d}T09:00:00+00:00", f"2035-12-{day:02d}T10:00:00+00:00",
            self.specialist_user, status)

    async def open_slots(self):
        await self.feed(text="/start")
        await self.feed(text="Записаться")
        await self.feed(callback="action:skip_test")
        await self.feed(callback="filter:apply")

    async def test_pagination_double_submit_failed_delivery_and_resend(self):
        slots = [self.slot(day) for day in range(1, 13)]
        await self.open_slots()
        self.assertEqual((await self.state(1).get_data())["visible_slots"], slots[:10], self.texts())
        await self.feed(callback="page:2")
        self.assertEqual((await self.state(1).get_data())["visible_slots"], slots[10:])
        await self.feed(callback=f"slot:select:{slots[10]}")
        with patch.object(self.adapter, "send_message", new=AsyncMock(return_value=False)):
            await asyncio.gather(self.feed(callback="comment:skip"), self.feed(callback="comment:skip"))
        rows = self.ports.list_bookings(self.student)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["slot_id"], slots[10])
        self.assertEqual(row["notified"], 0)
        self.assertEqual(row["start_at"].hour, 12)
        self.assertEqual(row["specialist"], "Mentor Name")
        self.assertIsNone(await self.state(1).get_state())
        with patch.object(self.adapter, "send_message", new=AsyncMock(return_value=True)) as send:
            await self.feed(text="Мои записи")
            await self.feed(text="Мои записи")
            self.assertEqual(send.await_count, 1)
        self.assertEqual(self.bookings.get_by_id(row["id"])["notified"], 1)
        await self.feed(callback=f"booking:cancel:{row['id']}")
        self.assertEqual(self.ports.list_bookings(self.student)[0]["status"], "cancelled")

    async def test_booking_history_statuses_owner_and_notified(self):
        statuses = ["booked", "confirmed", "cancelled", "completed", "no_show"]
        for day, status in enumerate(statuses, 1):
            self.bookings.insert(slot_id=self.slot(day), student_id=self.student, status=status)
        rows = self.ports.list_bookings(self.student)
        self.assertEqual([r["status"] for r in rows], statuses)
        self.assertEqual(self.ports.list_bookings(1), [])  # messenger_id is not users.id
        bid = rows[0]["id"]
        self.assertEqual(self.ports.set_notified(bid, 1, True).code, Codes.FORBIDDEN)
        self.assertEqual(self.bookings.get_by_id(bid)["notified"], 0)
        self.assertEqual(self.ports.set_notified(bid, self.student, True).code, Codes.OK)
        self.assertEqual(self.ports.set_notified(bid, self.student, False).code, Codes.OK)
        self.assertEqual(self.bookings.get_by_id(bid)["notified"], 0)
        self.assertEqual(self.ports.set_notified(999, self.student, True).code, Codes.NOT_FOUND)

    async def test_queue_candidates_join_position_leave(self):
        slot = self.slot(status="booked")
        await self.open_slots()
        self.assertEqual((await self.state(1).get_data())["queue_slots"], [slot])
        await self.feed(callback=f"queue:join:{slot}")
        rows = self.ports.list_queue(self.student)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["position"], 1)
        self.assertEqual(rows[0]["specialist"], "Mentor Name")
        self.assertEqual(rows[0]["start_at"].hour, 12)
        await self.feed(text="Очередь")
        self.assertTrue(any("Mentor Name" in (text or "") for text in self.texts()))
        await self.feed(callback=f"queue:leave:{slot}")
        self.assertEqual(self.ports.list_queue(self.student), [])

    async def test_candidates_filter_status_type_specialist_and_dates(self):
        expected = self.slot(status="booked")
        self.slot(2, "closed")
        self.slot(3)
        self.slot(4, "booked")
        filters = {"specialist_type": "mentor", "specialist_id": self.sid,
                   "from_at": "2035-12-01T12:00:00+03:00", "to_at": "2035-12-01T13:00:00+03:00"}
        self.assertEqual([r["id"] for r in self.ports.queue_candidates(filters)], [expected])
        self.assertEqual(self.ports.queue_candidates({**filters, "specialist_type": "psychologist"}), [])
        self.assertEqual(self.ports.queue_candidates({**filters, "specialist_id": self.sid+100}), [])

    async def test_specialist_crud_and_foreign_slot(self):
        await self.feed(3, "/start")
        await self.feed(3, callback="staff:create")
        await self.feed(3, "2035-12-01 12:00\n2035-12-01 13:00")
        rows = self.staff.list_slots(self.sid)
        self.assertEqual(len(rows), 1)
        slot = rows[0]["id"]
        self.assertEqual(rows[0]["start_at"].hour, 12)
        await self.feed(3, callback=f"staff:edit:{slot}")
        await self.feed(3, "2035-12-02 12:00\n2035-12-02 13:00")
        self.assertEqual(self.staff.list_slots(self.sid)[0]["start_at"].day, 2)
        other = self.users.create("44", "specialist", "Other Specialist")
        foreign = self.slot(3, specialist_id=self.specialists.create(other))
        await self.feed(3, callback=f"staff:delete:{foreign}")
        self.assertIsNotNone(self.slots.get(foreign))
        await self.feed(3, callback=f"staff:delete:{slot}")
        self.assertEqual(self.staff.list_slots(self.sid), [])

    async def test_missing_specialist_profile_and_all_slot_statuses(self):
        self.users.create("33", "specialist", "Missing Profile")
        await self.feed(33, "/start")
        await self.feed(33, "Мои слоты")
        await self.feed(33, callback="staff:create")
        self.assertIsNone(await self.state(33).get_state())
        self.assertIn("Действие недоступно.", self.texts())
        for day, status in enumerate(("free", "booked", "closed"), 1):
            self.slot(day, status)
        self.assertEqual([r["status"] for r in self.staff.list_slots(self.sid)], ["free", "booked", "closed"])
        await self.feed(3, "/start")
        await self.feed(3, "Мои слоты")
        markup = self.bot.session.make_request.call_args.args[1].reply_markup
        callbacks = [b.callback_data for line in markup.inline_keyboard for b in line]
        self.assertIn("staff:edit:1", callbacks)
        self.assertNotIn("staff:edit:2", callbacks)
        self.assertNotIn("staff:delete:3", callbacks)

    async def test_restart_recovers_with_production_ports(self):
        await self.open_slots()
        await self.dp.storage.close()
        self.dp = create_dispatcher(self.adapter, student_ports=self.ports, staff_ports=self.staff)
        await self.feed(text="ответ после рестарта")
        self.assertIn("сессия прервана, начните заново", self.texts())
        await self.feed(text="/menu")
        self.assertIsNone(await self.state(1).get_state())

    async def test_bootstrap_injects_production_repositories(self):
        from dataclasses import replace
        from services.settings import settings
        with patch("bot.main.config", replace(settings, DB_PATH=self.path)):
            deps = _init_services(self.adapter)
        try:
            self.assertIsInstance(deps["student_ports"], ConnectedStudentPorts)
            self.assertIsInstance(deps["student_ports"].ui_repo, UIRepository)
            self.assertEqual(deps["staff_ports"].specialist_id(self.specialist_user), self.sid)
            self.assertEqual(deps["student_ports"].list_bookings(self.student), [])
        finally:
            deps["database"].close()

    async def test_questionnaire_dependency_stays_explicit(self):
        # Do not replace Kirill's absent service with a fabricated questionnaire.
        with self.assertRaises(NotImplementedError):
            self.ports.start_test(self.student)
        self.assertEqual(self.ports.skip_test(self.student, None).code, Codes.TEST_SKIPPED)

    async def test_demo_seed_is_idempotent_on_real_sqlite(self):
        from scripts.seed_demo import seed_demo
        self.assertEqual(seed_demo(self.path)["slots"], 70)
        self.assertEqual(seed_demo(self.path), {"specialists": 0, "slots": 0, "student": 0})
        self.assertEqual(len(self.slots.list_free(limit=100)), 70)

    async def test_service_rejects_past_and_exact_start_without_ui(self):
        from datetime import datetime, timezone
        now = datetime(2035, 12, 1, 9, tzinfo=timezone.utc)
        BookingService.init(self.slots, self.bookings, clock=lambda: now)
        slot = self.slot()
        self.assertEqual(BookingService.book(self.student, slot).code, Codes.CLOSED)
        BookingService.init(self.slots, self.bookings, clock=lambda: now.replace(hour=10))
        self.assertEqual(BookingService.book(self.student, slot).code, Codes.CLOSED)
        self.assertEqual(self.slots.get(slot)["status"], "free")
        self.assertEqual(self.bookings.list_active_by_slot(slot), [])

    async def test_service_repeated_cancel_preserves_new_booking_even_with_stale_read(self):
        slot = self.slot()
        bid = BookingService.book(self.student, slot).data["booking_id"]
        old_active = self.bookings.get_by_id(bid)
        self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.OK)
        new_bid = BookingService.book(1, slot).data["booking_id"]
        self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.OK)
        cancelled = self.bookings.get_by_id(bid)
        # Simulate a second cancellation that read the old active status before
        # the first cancellation committed. Real SQL must still be conditional.
        with patch.object(self.bookings, "get_by_id", side_effect=[old_active, cancelled]):
            self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.OK)
        self.assertEqual(self.slots.get(slot)["status"], "booked")
        self.assertEqual(self.bookings.get_by_id(new_bid)["status"], "booked")

    async def test_service_does_not_cancel_terminal_or_foreign_booking(self):
        for day, status in enumerate(("completed", "no_show"), 1):
            slot = self.slot(day)
            bid = self.bookings.insert(slot_id=slot, student_id=self.student, status=status)
            self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.CLOSED)
            self.assertEqual(self.bookings.get_by_id(bid)["status"], status)
        slot = self.slot(3)
        bid = BookingService.book(1, slot).data["booking_id"]
        self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.FORBIDDEN)
        self.assertEqual(self.slots.get(slot)["status"], "booked")

    async def test_service_checks_time_again_in_atomic_slot_update(self):
        slot = self.slot()
        old = self.slots.get(slot)
        with patch.object(self.slots, "get", return_value=old):
            self.slots.edit(slot, "2000-01-01T09:00:00Z", "2000-01-01T10:00:00Z")
            result = BookingService.book(self.student, slot)
        self.assertNotEqual(result.code, Codes.BOOKED)
        self.assertEqual(self.slots.get(slot)["status"], "free")
        self.assertEqual(self.bookings.list_active_by_slot(slot), [])
