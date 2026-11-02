import asyncio
import unittest
from unittest.mock import patch
from tests import test_week1 as support
from bot.main import create_dispatcher
from services.results import Codes, Result
from messenger.student_view import render
from handlers.common import guard


class Ports:
    def __init__(self):
        self.bookings = []
        self.queue = []
        self.flags = []
    def list_bookings(self, user_id):
        return self.bookings
    def list_queue(self, user_id):
        return self.queue
    def queue_candidates(self, filters):
        return [{"id": 9}]
    def set_notified(self, booking_id, user_id, value):
        self.flags.append((booking_id, user_id, value))
        for row in self.bookings:
            if row["id"] == booking_id:
                row["notified"] = value


class StudentWorkflows(unittest.IsolatedAsyncioTestCase):
    feed = support.WeekOne.feed
    texts = support.WeekOne.texts
    state = support.WeekOne.state
    asyncTearDown = support.WeekOne.asyncTearDown

    async def asyncSetUp(self):
        await support.WeekOne.asyncSetUp(self)
        await self.dp.storage.close()
        self.ports = Ports()
        self.dp = create_dispatcher(self.adapter, student_ports=self.ports)
        self.rows = [{"id": n, "start_at": "2030-12-01T09:00:00+00:00", "specialist": "Иван", "specialist_id": 10} for n in range(1, 12)]
        self.slot_patch = patch("handlers.student.SlotService.list_free", side_effect=lambda **kw: self.rows)
        self.slot_patch.start()
        self.addCleanup(self.slot_patch.stop)

    async def open_slots(self):
        await self.feed(text="/start")
        await self.feed(text="Записаться")
        await self.feed(callback="action:skip_test")
        await self.feed(callback="filter:apply")

    async def test_booking_pagination_and_double_submit(self):
        await self.open_slots()
        self.assertEqual(len((await self.state(1).get_data())["visible_slots"]), 10)
        await self.feed(callback="page:2")
        self.assertEqual((await self.state(1).get_data())["visible_slots"], [11])
        await self.feed(callback="slot:select:11")
        with patch("handlers.student.BookingService.book", return_value=Result(Codes.BOOKED, {"booking_id": 30})) as book:
            await asyncio.gather(self.feed(callback="comment:skip"), self.feed(callback="comment:skip"))
            book.assert_called_once_with(1, 11, None)
        self.assertEqual(self.ports.flags, [(30, 1, True)])
        self.assertIsNone(await self.state(1).get_state())

    async def test_delivery_false_and_slot_taken(self):
        await self.open_slots()
        await self.feed(callback="slot:select:1")
        with patch("handlers.student.BookingService.book", return_value=Result(Codes.BOOKED, {"booking_id": 31})), patch.object(self.adapter, "send_message", return_value=False):
            await self.feed(text="Комментарий")
        self.assertEqual(self.ports.flags[-1], (31, 1, False))
        await self.feed(text="Записаться")
        await self.feed(callback="action:skip_test")
        await self.feed(callback="filter:apply")
        await self.feed(callback="slot:select:1")
        with patch("handlers.student.BookingService.book", return_value=Result(Codes.SLOT_TAKEN)):
            await self.feed(callback="comment:skip")
        self.assertIn(render(Codes.SLOT_TAKEN), self.texts())

    async def test_resend_only_undelivered_and_current_booking_actions(self):
        self.ports.bookings = [dict(self.rows[0], id=40, slot_id=1, notified=False, status="booked")]
        await self.feed(text="/start")
        with patch("handlers.student.BookingService.resend_if_not_notified", return_value=True) as resend:
            await self.feed(text="Мои записи")
            await self.feed(text="Мои записи")
            resend.assert_called_once_with(40, 1)
        self.assertEqual(self.ports.flags, [(40, 1, True)])
        with patch("handlers.student.BookingService.cancel", return_value=Result(Codes.CLOSED)) as cancel:
            await self.feed(callback="booking:cancel:40")
            cancel.assert_called_once_with(1, 40)
        self.assertIn(render(Codes.CLOSED), self.texts())
        with patch("handlers.student.BookingService.book", return_value=Result(Codes.DUPLICATE)) as book:
            await self.feed(callback="booking:retry:40")
            book.assert_called_once_with(1, 1)
        self.assertIn(render(Codes.DUPLICATE), self.texts())
        self.ports.bookings = []
        with patch("handlers.student.BookingService.cancel") as cancel:
            await self.feed(callback="booking:cancel:40")
            cancel.assert_not_called()

    async def test_queue_join_position_leave(self):
        self.rows = []
        await self.open_slots()
        with patch("handlers.student.WaitlistService.join", return_value=Result(Codes.WAITLIST_JOINED, {"position": 2})) as join:
            await self.feed(callback="queue:join:9")
            join.assert_called_once_with(9, 1)
        self.ports.queue = [{"id": 12, "slot_id": 9, "status": "waiting"}]
        with patch("handlers.student.WaitlistService.my_position", return_value=1) as position:
            await self.feed(text="Очередь")
            position.assert_called_once_with(9, 1)
        with patch("handlers.student.WaitlistService.leave", return_value=Result(Codes.WAITLIST_LEFT)) as leave:
            await self.feed(callback="queue:leave:9")
            leave.assert_called_once_with(9, 1)
        self.assertIn(render(Codes.WAITLIST_LEFT), self.texts())

    async def test_guard_action_and_forged_student_callback(self):
        await self.feed(2, "/start")
        with patch("handlers.common.guard", wraps=guard) as check:
            await self.feed(2, callback="booking:cancel:40")
            check.assert_awaited_with(2, "cancel")
        self.assertIn(render(Codes.ACCESS_DENIED), self.texts())

    async def test_internal_id_separate_from_messenger_id(self):
        await self.open_slots()
        await self.feed(callback="slot:select:1")
        with patch("services.user_service.UserService.get_by_messenger_id", return_value={"id": 100, "role": "student", "is_active": True}), patch("handlers.student.BookingService.book", return_value=Result(Codes.BOOKED, {"booking_id": 50})) as book:
            await self.feed(callback="comment:skip")
            book.assert_called_once_with(100, 1, None)
        self.assertEqual(self.ports.flags[-1], (50, 100, True))

    async def test_failed_resend_remains_pending(self):
        self.ports.bookings = [dict(self.rows[0], id=41, slot_id=1, notified=False, status="booked")]
        await self.feed(text="/start")
        with patch("handlers.student.BookingService.resend_if_not_notified", return_value=True), patch.object(self.adapter, "send_message", side_effect=OSError("offline")):
            with self.assertLogs("handlers.student", level="ERROR"):
                await self.feed(text="Мои записи")
        self.assertFalse(self.ports.bookings[0]["notified"])
        self.assertEqual(self.ports.flags[-1], (41, 1, False))

    async def test_stale_slot_and_invalid_page(self):
        await self.open_slots()
        with patch("handlers.student.BookingService.book") as book:
            await self.feed(callback="slot:select:999")
            await self.feed(callback="page:999")
            book.assert_not_called()
        self.assertIn(render(Codes.INVALID), self.texts())
