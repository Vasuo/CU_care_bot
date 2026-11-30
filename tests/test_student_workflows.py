import asyncio
import unittest
from unittest.mock import patch
from tests import test_week1 as support
from bot.main import create_dispatcher
from services.results import Codes, Result
from messenger.student_view import render
from handlers.common import guard
from handlers.student_ports import StudentPorts


class Ports(StudentPorts):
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
            book.assert_not_called()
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
        def leave_queue(*args):
            self.ports.queue = []
            return Result(Codes.WAITLIST_LEFT)
        with patch("handlers.student.WaitlistService.leave", side_effect=leave_queue) as leave:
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

    async def test_cancel_refresh_and_double_tap(self):
        self.ports.bookings = [dict(self.rows[0], id=60, slot_id=1, notified=True, status="booked")]
        await self.feed(text="/start")
        def cancel_once(*args):
            self.ports.bookings[0]["status"] = "cancelled"
            return Result(Codes.OK)
        with patch("handlers.student.BookingService.cancel", side_effect=cancel_once) as cancel:
            await asyncio.gather(self.feed(callback="booking:cancel:60"), self.feed(callback="booking:cancel:60"))
            cancel.assert_called_once_with(1, 60)
        methods = [c.args[1] for c in self.bot.session.make_request.call_args_list]
        edits = [m for m in methods if getattr(m, "__api_method__", "") == "editMessageText"]
        self.assertTrue(edits)
        self.assertIn(render("bookings_empty"), edits[-1].text)
        callbacks = [b.callback_data for row in edits[-1].reply_markup.inline_keyboard for b in row]
        self.assertNotIn("booking:cancel:60", callbacks)
        self.assertIsNone(await self.state(1).get_state())

    async def test_terminal_status_cancel_does_not_call_service(self):
        await self.feed(text="/start")
        for status in ("cancelled", "completed", "no_show"):
            self.ports.bookings = [dict(self.rows[0], id=61, slot_id=1, notified=True, status=status)]
            with patch("handlers.student.BookingService.cancel") as cancel:
                await self.feed(callback="booking:cancel:61")
                cancel.assert_not_called()

    async def test_list_refresh_falls_back_when_edit_fails(self):
        self.ports.bookings = [dict(self.rows[0], id=62, slot_id=1, notified=True, status="cancelled")]
        await self.feed(text="/start")
        with patch.object(self.adapter, "edit_message", return_value=False):
            await self.feed(callback="booking:cancel:62")
        self.assertTrue(any("Мои записи:" in (t or "") and render("bookings_empty") in t for t in self.texts()))

    async def test_no_confirmation_resend_for_cancelled_booking(self):
        self.ports.bookings = [dict(self.rows[0], id=63, slot_id=1, notified=False, status="cancelled")]
        await self.feed(text="/start")
        with patch("handlers.student.BookingService.resend_if_not_notified") as resend:
            await self.feed(text="Мои записи")
            resend.assert_not_called()
        self.assertEqual(self.ports.flags, [])

    async def test_notified_storage_failure_does_not_hide_list(self):
        self.ports.bookings = [dict(self.rows[0], id=64, slot_id=1, notified=False, status="booked")]
        await self.feed(text="/start")
        with patch("handlers.student.BookingService.resend_if_not_notified", return_value=True), patch.object(self.ports, "set_notified", side_effect=OSError("storage failed")):
            with self.assertLogs("handlers.student", level="ERROR"):
                await self.feed(text="Мои записи")
        self.assertTrue(any("Мои записи:" in (t or "") for t in self.texts()))
        self.assertFalse(self.ports.bookings[0]["notified"])

    async def test_enriched_booking_result_renders_without_duplicate_kwargs(self):
        await self.open_slots()
        await self.feed(callback="slot:select:1")
        result = Result(Codes.BOOKED, {"booking_id": 65, "date": "01.12.2030", "specialist": "Лев"})
        with patch("handlers.student.BookingService.book", return_value=result):
            await self.feed(callback="comment:skip")
        self.assertEqual(self.ports.flags, [(65, 1, True)])
        self.assertTrue(any("01.12.2030, Лев" in (t or "") for t in self.texts()))

    async def test_old_queue_button_invalidated_by_free_slots(self):
        saved = self.rows
        self.rows = []
        await self.open_slots()
        self.assertEqual((await self.state(1).get_data())["queue_slots"], [9])
        self.rows = saved
        await self.feed(callback="filter:apply")
        with patch("handlers.student.WaitlistService.join") as join:
            await self.feed(callback="queue:join:9")
            join.assert_not_called()
        self.assertEqual(await self.state(1).get_state(), "student:filters")

    async def test_old_queue_button_does_not_interrupt_comment(self):
        await self.open_slots()
        await self.state(1).update_data(queue_slots=[9])
        await self.feed(callback="slot:select:1")
        with patch("handlers.student.WaitlistService.join") as join:
            await self.feed(callback="queue:join:9")
            join.assert_not_called()
        self.assertEqual(await self.state(1).get_state(), "student:comment")

    async def test_questionnaire_ui_four_questions_and_recommendation(self):
        def question(index):
            # Это fake источника вопросов Васко, а не настоящий опрос/рекомендатель.
            return Result(Codes.OK, {"test_id": "test-session", "question": {
                "id": index, "text": f"Вопрос {index}", "options": ["Вариант А", "Вариант Б"]}})
        results = [question(2), question(3), question(4), Result(Codes.RECOMMENDATION, {"recommendation": "mentor"})]
        with patch.object(self.ports, "start_test", return_value=question(1)) as start, patch.object(self.ports, "answer_test", side_effect=results) as answer:
            await self.feed(text="/start")
            await self.feed(text="Записаться")
            start.assert_called_once_with(1)
            for index in range(1, 5):
                data = await self.state(1).get_data()
                self.assertEqual(data["question"]["id"], index)
                with patch("handlers.common.guard", wraps=guard) as check:
                    await self.feed(callback=f"test:answer:{data['question_token']}:1")
                    check.assert_awaited_with(1, "test_start")
                self.assertEqual(answer.call_args.args, (1, "test-session", index, 1))
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        self.assertEqual(await self.state(1).get_data(), {"type": "mentor", "filter_specialists": ["10"]})
        await self.feed(callback="filter:type:psychologist")
        self.assertEqual((await self.state(1).get_data())["type"], "psychologist")

    async def test_question_double_tap_and_skip_mid_test(self):
        question = {"id": 1, "text": "Вопрос", "options": ["Да", "Нет"]}
        with patch.object(self.ports, "start_test", return_value=Result(Codes.OK, {"test_id": 1, "question": question})), patch.object(self.ports, "answer_test", return_value=Result(Codes.OK, {"question": dict(question, id=2)})) as answer:
            await self.feed(text="/start")
            await self.feed(text="Записаться")
            token = (await self.state(1).get_data())["question_token"]
            await asyncio.gather(self.feed(callback=f"test:answer:{token}:0"), self.feed(callback=f"test:answer:{token}:0"))
            answer.assert_called_once_with(1, 1, 1, 0)
            await self.feed(callback="action:skip_test")
            await self.feed(callback=f"test:answer:{token}:0")
            answer.assert_called_once()
        self.assertNotIn("test_id", await self.state(1).get_data())

    async def test_questionnaire_business_refusal_clears_state(self):
        with patch.object(self.ports, "start_test", return_value=Result(Codes.FORBIDDEN)):
            await self.feed(text="/start")
            await self.feed(text="Записаться")
        self.assertIn(render(Codes.FORBIDDEN), self.texts())
        self.assertIsNone(await self.state(1).get_state())

    async def test_unconnected_question_answer_keeps_skip_available(self):
        question = {"id": 1, "text": "Вопрос", "options": ["Да"]}
        with patch.object(self.ports, "start_test", return_value=Result(Codes.OK, {"test_id": 1, "question": question})):
            await self.feed(text="/start")
            await self.feed(text="Записаться")
            data = await self.state(1).get_data()
            await self.feed(callback=f"test:answer:{data['question_token']}:0")
        self.assertEqual(await self.state(1).get_state(), "student:test")
        self.assertIn(render("unavailable"), self.texts())
        await self.feed(callback="action:skip_test")
        self.assertEqual(await self.state(1).get_state(), "student:filters")

    async def test_initial_filters_offer_specialist_without_extra_click(self):
        await self.feed(text="/start")
        await self.feed(text="Записаться")
        await self.feed(callback="action:skip_test")
        method = self.bot.session.make_request.call_args.args[1]
        self.assertIn("filter:specialist:10", [b.callback_data for row in method.reply_markup.inline_keyboard for b in row])

    async def test_slots_sorted_chronologically_before_paging(self):
        self.rows = list(reversed(self.rows))
        self.rows[-1] = dict(self.rows[-1], start_at="2030-11-01T09:00:00+00:00")
        await self.open_slots()
        self.assertEqual((await self.state(1).get_data())["visible_slots"], list(range(1, 11)))
        await self.feed(callback="page:2")
        self.assertEqual((await self.state(1).get_data())["visible_slots"], [11])

    async def test_document_keeps_question_and_comment_states(self):
        await self.feed(text="/start")
        await self.feed(text="Записаться")
        await self.feed(document=True)
        self.assertEqual(await self.state(1).get_state(), "student:test")
        await self.feed(callback="action:skip_test")
        await self.feed(callback="filter:apply")
        await self.feed(callback="slot:select:1")
        await self.feed(document=True)
        self.assertEqual(await self.state(1).get_state(), "student:comment")

    async def test_menu_does_not_submit_comment_or_get_trapped_in_fsm(self):
        await self.feed(text="/start")
        for current_state in ("student:test", "student:filters", "student:comment"):
            for menu, heading in (("Мои записи", "bookings"), ("Очередь", "queue")):
                await self.state(1).set_state(current_state)
                await self.state(1).set_data({"slot_id": 1})
                with patch("handlers.student.BookingService.book") as book:
                    await self.feed(text=menu)
                    book.assert_not_called()
                self.assertIsNone(await self.state(1).get_state())
                self.assertTrue(any(render(heading) in (t or "") for t in self.texts()))
