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
        self.sid = self.specialists.create(self.specialist_user, "psychologist")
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
        filters = {"specialist_type": "psychologist", "specialist_id": self.sid,
                   "from_at": "2035-12-01T12:00:00+03:00", "to_at": "2035-12-01T13:00:00+03:00"}
        self.assertEqual([r["id"] for r in self.ports.queue_candidates(filters)], [expected])
        self.assertEqual(self.ports.queue_candidates({**filters, "specialist_type": "mentor"}), [])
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
        pending = (await self.state(3).get_data())["pending_delete"]
        self.assertIsNotNone(self.slots.get(slot))
        await self.feed(3, callback=f"staff:delete_yes:{slot}:{pending['token']}")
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
        from scripts.seed_demo import seed_demo, PEOPLE, SLOT_HOURS_UTC, DAYS
        # Ожидание выводим из констант сида: иначе тест расходится с демо-данными
        # при любом изменении состава специалистов.
        specialists = sum(1 for _, _, role, _ in PEOPLE if role == "specialist")
        expected_slots = specialists * len(SLOT_HOURS_UTC) * DAYS
        self.assertEqual(seed_demo(self.path)["slots"], expected_slots)
        self.assertEqual(seed_demo(self.path),
                         {"users": 0, "specialists": 0, "slots": 0})
        self.assertEqual(len(self.slots.list_free(limit=200)), expected_slots)

    async def test_no_slots_does_not_offer_an_empty_queue(self):
        self.slot(status="closed")
        await self.open_slots()
        from messenger.student_view import render
        from services.results import render as business_render
        self.assertIn(render("no_slots_or_queue"), self.texts())
        self.assertNotIn(business_render(Codes.NO_SLOTS), self.texts())
        self.assertNotIn(render("queue"), self.texts())
        data = await self.state(1).get_data()
        self.assertEqual(data["visible_slots"], [])
        self.assertEqual(data["queue_slots"], [])
        markup = self.bot.session.make_request.call_args.args[1].reply_markup
        callbacks = [b.callback_data for line in markup.inline_keyboard for b in line]
        self.assertIn("filter:back", callbacks)
        self.assertFalse(any(value.startswith(("slot:select:", "queue:join:")) for value in callbacks))
        await self.feed(callback="filter:back")
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        await self.feed(callback="slot:select:1")
        self.assertEqual(self.ports.list_bookings(self.student), [])

    async def test_other_student_takes_slot_before_selection_or_confirmation(self):
        for day, stage in ((1, "selection"), (2, "confirmation")):
            with self.subTest(stage=stage):
                slot = self.slot(day)
                await self.open_slots()
                if stage == "confirmation":
                    await self.feed(callback=f"slot:select:{slot}")
                    self.assertEqual(await self.state(1).get_state(), "student:comment")
                self.assertEqual(BookingService.book(1, slot).code, Codes.BOOKED)
                if stage == "selection":
                    await self.feed(callback=f"slot:select:{slot}")
                else:
                    await self.feed(callback="comment:skip")
                self.assertEqual(self.ports.list_bookings(self.student), [])
                self.assertEqual(len(self.bookings.list_active_by_slot(slot)), 1)
                self.assertEqual(await self.state(1).get_state(), "student:filters")
                self.assertEqual((await self.state(1).get_data())["visible_slots"], [])
        self.assertFalse(any("Вы записаны:" in (text or "") for text in self.texts()))

    async def test_retry_of_cancelled_booking_cannot_take_occupied_slot(self):
        slot = self.slot()
        result = BookingService.book(self.student, slot)
        bid = result.data["booking_id"]
        self.assertEqual(BookingService.cancel(self.student, bid).code, Codes.OK)
        self.assertEqual(BookingService.book(1, slot).code, Codes.BOOKED)
        await self.feed(text="/start")
        await self.feed(callback=f"booking:retry:{bid}")
        self.assertEqual([r["status"] for r in self.ports.list_bookings(self.student)], ["cancelled"])
        self.assertEqual(len(self.bookings.list_active_by_slot(slot)), 1)
        self.assertFalse(any("Вы записаны:" in (text or "") for text in self.texts()))

    async def test_old_comment_button_cannot_confirm_another_slot(self):
        first, second = self.slot(1), self.slot(2)
        await self.open_slots()
        await self.feed(callback=f"slot:select:{first}")
        old_token = (await self.state(1).get_data())["booking_token"]
        await self.feed(callback="menu:back")
        await self.open_slots()
        await self.feed(callback=f"slot:select:{second}")
        await self.feed(callback=f"comment:skip:{old_token}")
        self.assertEqual(self.ports.list_bookings(self.student), [])
        self.assertEqual(await self.state(1).get_state(), "student:comment")
        await self.feed(callback="comment:skip")
        self.assertEqual([r["slot_id"] for r in self.ports.list_bookings(self.student)], [second])
        self.assertEqual(self.slots.get(first)["status"], "free")

    async def test_retry_past_slot_does_not_create_booking(self):
        slot = self.slots.create(self.sid, "2000-01-01T09:00:00Z", "2000-01-01T10:00:00Z")
        bid = self.bookings.insert(slot_id=slot, student_id=self.student, status="cancelled")
        await self.feed(text="/start")
        await self.feed(callback=f"booking:retry:{bid}")
        self.assertEqual(self.bookings.list_active_by_slot(slot), [])
        self.assertEqual(self.slots.get(slot)["status"], "free")

    async def test_slot_starting_while_entering_comment_is_rejected(self):
        from datetime import datetime, timezone
        class FutureClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2036, 1, 1, tzinfo=timezone.utc)
        slot = self.slot()
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot}")
        with patch("handlers.student.datetime", FutureClock):
            await self.feed(callback="comment:skip")
        self.assertEqual(self.ports.list_bookings(self.student), [])
        self.assertEqual(self.slots.get(slot)["status"], "free")

    async def test_repeated_cancel_does_not_release_other_students_booking(self):
        slot = self.slot()
        bid = BookingService.book(self.student, slot).data["booking_id"]
        await self.feed(text="/start")
        await self.feed(callback=f"booking:cancel:{bid}")
        other_bid = BookingService.book(1, slot).data["booking_id"]
        await self.feed(callback=f"booking:cancel:{bid}")
        self.assertEqual(self.slots.get(slot)["status"], "booked")
        self.assertEqual(self.bookings.get_by_id(other_bid)["status"], "booked")

    async def test_slot_edited_during_comment_requires_new_selection(self):
        slot = self.slot()
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot}")
        self.slots.edit(slot, "2035-12-02T09:00:00+00:00", "2035-12-02T10:00:00+00:00")
        await self.feed(callback="comment:skip")
        self.assertEqual(self.ports.list_bookings(self.student), [])
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        self.assertTrue(any("Время выбранного слота изменилось" in (text or "") for text in self.texts()))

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
