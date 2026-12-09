"""Navigation/form regression checks with production ports and temporary SQLite."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from aiogram.types import Chat, Message
from handlers.common import guard
from services.booking_service import BookingService
from services.waitlist_service import WaitlistService
from tests import test_ux as support


class Navigation(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = support.UserExperience.asyncSetUp
    asyncTearDown = support.UserExperience.asyncTearDown
    feed = support.UserExperience.feed
    state = support.UserExperience.state
    texts = support.UserExperience.texts
    slot = support.UserExperience.slot
    open_slots = support.UserExperience.open_slots
    buttons = support.UserExperience.buttons

    def actions(self, prefix):
        return [b.callback_data for b in self.buttons() if b.callback_data.startswith(prefix)]

    async def test_history_pagination_newest_first_and_no_duplicate_rows(self):
        bids = [self.bookings.insert(slot_id=self.slot(day), student_id=self.student, status="completed") for day in range(1, 13)]
        await self.feed(text="/start")
        await self.feed(callback="booking:history")
        seen = self.actions("booking:new:")
        self.assertEqual(seen, [f"booking:new:{bid}" for bid in reversed(bids[7:])])
        self.assertIn("Страница 1 из 3", self.texts()[-1])
        for page in (2, 3):
            await self.feed(callback=f"booking:list:history:{page}")
            seen += self.actions("booking:new:")
        self.assertEqual(seen, [f"booking:new:{bid}" for bid in reversed(bids)])
        self.assertNotIn("booking:list:history:4", self.actions("booking:list:"))

    async def test_upcoming_list_clamps_page_after_last_entry_cancelled(self):
        bids = [BookingService.book(self.student, self.slot(day)).data["booking_id"] for day in range(1, 7)]
        await self.feed(text="/start")
        await self.feed(callback="booking:list:upcoming:2")
        self.assertEqual(self.actions("booking:cancel:"), [f"booking:cancel:{bids[-1]}"])
        BookingService.cancel(self.student, bids[-1])
        await self.feed(callback="booking:list:upcoming:2")
        self.assertEqual(len(self.actions("booking:cancel:")), 5)
        self.assertIn("Страница 1 из 1", self.texts()[-1])

    async def test_queue_choices_and_memberships_paginate(self):
        slots = [self.slot(day, "booked") for day in range(1, 7)]
        await self.open_slots()
        self.assertEqual((await self.state(1).get_data())["queue_slots"], slots[:5])
        await self.feed(callback="queue:choices:2")
        self.assertEqual(self.actions("queue:join:"), [f"queue:join:{slots[-1]}"])
        await self.feed(callback=f"queue:join:{slots[0]}")
        self.assertEqual(self.ports.list_queue(self.student), [])
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        for slot in slots:
            WaitlistService.join(slot, self.student)
        await self.feed(text="Очередь")
        self.assertEqual(len(self.actions("queue:leave:")), 5)
        await self.feed(callback="queue:list:2")
        self.assertEqual(self.actions("queue:leave:"), [f"queue:leave:{slots[-1]}"])
        WaitlistService.leave(slots[-1], self.student)
        await self.feed(callback="queue:list:2")
        self.assertIn("Страница 1 из 1", self.texts()[-1])

    async def test_staff_pagination_puts_upcoming_before_past(self):
        past = self.slots.create(self.sid, "2020-01-01T09:00:00Z", "2020-01-01T10:00:00Z", self.specialist_user)
        slots = [self.slot(day) for day in range(6, 0, -1)]
        await self.feed(3, "/start")
        await self.feed(3, "Мои слоты")
        self.assertEqual(self.actions("staff:edit:"), [f"staff:edit:{sid}" for sid in list(reversed(slots))[:5]])
        await self.feed(3, callback="staff:page:2")
        self.assertEqual(self.actions("staff:edit:"), [f"staff:edit:{slots[0]}", f"staff:edit:{past}"])

    async def test_selected_card_and_booking_result_navigation(self):
        slot = self.slot()
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot}")
        card = self.texts()[-1]
        for expected in ("Mentor Name", "Психолог", "01.12.2035 12:00", "01.12.2035 13:00", "Europe/Moscow"):
            self.assertIn(expected, card)
        await self.feed(callback="comment:skip")
        self.assertEqual(len(self.ports.list_bookings(self.student)), 1)
        self.assertIn("menu:my_bookings", self.actions("menu:"))

    async def test_delete_cancel_changed_slot_and_repeat_confirmation(self):
        slot = self.slot()
        await self.feed(3, "/start")
        await self.feed(3, callback=f"staff:delete:{slot}")
        old = self.actions("staff:delete_yes:")[0]
        self.assertIsNotNone(self.slots.get(slot))
        await self.feed(3, callback="staff:slots")
        await self.feed(3, callback=old)
        self.assertIsNotNone(self.slots.get(slot))
        await self.feed(3, callback=f"staff:delete:{slot}")
        confirm = self.actions("staff:delete_yes:")[0]
        self.slots.edit(slot, "2035-12-01T10:00:00Z", "2035-12-01T11:00:00Z")
        await self.feed(3, callback=confirm)
        self.assertIsNotNone(self.slots.get(slot))
        self.assertTrue(any("Время слота изменилось" in (t or "") for t in self.texts()))
        await self.feed(3, callback=f"staff:delete:{slot}")
        confirm = self.actions("staff:delete_yes:")[0]
        with patch("handlers.common.guard", wraps=guard) as check:
            await self.feed(3, callback=confirm)
            check.assert_awaited_with(3, "slot_delete")
        self.assertIsNone(self.slots.get(slot))
        await self.feed(3, callback=confirm)
        self.assertIn("экран устарел", self.texts()[-1])

    async def test_delete_rechecks_booking_and_profile_ownership(self):
        slot = self.slot()
        await self.feed(3, "/start")
        await self.feed(3, callback=f"staff:delete:{slot}")
        confirm = self.actions("staff:delete_yes:")[0]
        BookingService.book(self.student, slot)
        await self.feed(3, callback=confirm)
        self.assertEqual(self.slots.get(slot)["status"], "booked")
        other_user = self.users.create("7", "specialist", "Other")
        other_sid = self.specialists.create(other_user, "psychologist")
        other_slot = self.slot(2, specialist_id=other_sid)
        await self.feed(3, callback=f"staff:delete:{other_slot}")
        self.assertIsNotNone(self.slots.get(other_slot))
        self.assertIsNone(await self.state(3).get_state())

    async def test_quick_dates_durations_and_stale_buttons(self):
        await self.feed(3, "/start")
        for index, minutes in enumerate((30, 45, 60)):
            await self.feed(3, callback="staff:create")
            dates = self.actions("staff:date:")
            self.assertEqual(len(dates), 7)
            chosen = dates[1]
            await self.feed(3, callback=chosen)
            await self.feed(3, f"{10 + index:02d}:00")
            duration = next(action for action in self.actions("staff:duration:") if action.endswith(f":{minutes}"))
            with patch("handlers.common.guard", wraps=guard) as check:
                await self.feed(3, callback=duration)
                check.assert_awaited_with(3, "slot_create")
            data = await self.state(3).get_data()
            start, end = map(datetime.fromisoformat, data["pending_interval"])
            self.assertEqual(end - start, timedelta(minutes=minutes))
            await self.feed(3, callback=chosen)
            await self.feed(3, callback=duration)
            self.assertEqual((await self.state(3).get_data())["pending_interval"], data["pending_interval"])
            await self.feed(3, callback=f"staff:save:{data['save_token']}")
            self.assertEqual(len(self.staff.list_slots(self.sid)), index + 1)

    async def test_bulk_day_shortcuts_preview_and_old_button_rejection(self):
        await self.feed(2, "/start")
        for first, last, choice, count in (("2035-12-03", "2035-12-09", "weekdays", 5), ("2035-12-10", "2035-12-16", "all", 12)):
            await self.feed(2, callback="admin:create_slots")
            await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
            for value in (first, last, "10:00", "11:00", "60"):
                await self.feed(2, value)
            action = next(action for action in self.actions("admin:bulk_days:") if action.endswith(f":{choice}"))
            await self.feed(2, callback=action)
            data = await self.state(2).get_data()
            self.assertEqual(data["bulk_fields"][-1], "1,2,3,4,5" if choice == "weekdays" else "1,2,3,4,5,6,7")
            await self.feed(2, callback=action)
            self.assertEqual((await self.state(2).get_data())["bulk_token"], data["bulk_token"])
            await self.feed(2, callback=f"admin:bulk_save:{data['bulk_token']}")
            self.assertEqual(len(self.staff.list_slots(self.sid)), count)

    async def test_stale_buttons_preserve_active_form(self):
        slot = self.slot()
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot}")
        data = await self.state(1).get_data()
        for action in ("page:2", "booking:list:history:2", "booking:retry:999", "queue:leave:999"):
            await self.feed(callback=action)
            self.assertIn("экран устарел", self.texts()[-1])
            self.assertEqual(await self.state(1).get_data(), data)
            self.assertEqual(await self.state(1).get_state(), "student:comment")
        await self.feed(callback="comment:skip")
        self.assertEqual(len(self.ports.list_bookings(self.student)), 1)

    async def test_first_old_callback_after_restart_explains_recovery(self):
        from bot.main import create_dispatcher
        await self.open_slots()
        await self.dp.storage.close()
        self.dp = create_dispatcher(self.adapter, student_ports=self.ports, staff_ports=self.staff)
        await self.feed(callback="comment:skip:00000000")
        self.assertIn("экран устарел", self.texts()[-1])
        self.assertIn("menu:my_bookings", self.actions("menu:"))
        self.assertEqual(self.ports.list_bookings(self.student), [])
        await self.feed(callback="menu:my_bookings")
        self.assertIn("Мои записи:", self.texts()[-1])

    async def test_field_errors_preserve_previous_answers(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
        await self.feed(2, "2035-02-30")
        self.assertIn("существующую дату", self.texts()[-1])
        await self.feed(2, "2035-12-03")
        await self.feed(2, "2035-12-01")
        self.assertIn("не раньше первой", self.texts()[-1])
        self.assertEqual((await self.state(2).get_data())["bulk_fields"], [str(self.sid), "2035-12-03"])
        for value in ("2035-12-03", "10:00"):
            await self.feed(2, value)
        await self.feed(2, "09:00")
        self.assertIn("позже начала", self.texts()[-1])
        await self.feed(2, "11:00")
        await self.feed(2, "0")
        self.assertIn("от 1 до 1440", self.texts()[-1])
        await self.feed(2, "60")
        await self.feed(2, "8")
        self.assertIn("номера дней от 1 до 7", self.texts()[-1])
        self.assertEqual(len((await self.state(2).get_data())["bulk_fields"]), 6)

    async def test_completed_prompt_buttons_removed_even_after_text_submission(self):
        serial = 1000
        fail_cleanup = False

        async def http(bot, method, **kwargs):
            nonlocal serial
            if method.__api_method__ == "editMessageReplyMarkup":
                if fail_cleanup:
                    raise OSError("simulated cleanup failure")
                return True
            if method.__api_method__ in {"sendMessage", "editMessageText"}:
                serial += 1
                return Message(message_id=serial, chat=Chat(id=int(method.chat_id), type="private"),
                               date=datetime.now(timezone.utc), text=method.text)
            return True

        self.bot.session.make_request.side_effect = http
        for day in (1, 2):
            slot = self.slot(day)
            await self.open_slots()
            await self.feed(callback=f"slot:select:{slot}")
            reference = (await self.state(1).get_data())["ui_prompt"]
            fail_cleanup = day == 2
            await self.feed(text="Комментарий")
            edits = [call.args[1] for call in self.bot.session.make_request.call_args_list
                     if call.args[1].__api_method__ == "editMessageReplyMarkup"]
            self.assertTrue(any(edit.message_id == reference["message_id"] and edit.reply_markup is None for edit in edits))
            self.assertEqual(len(self.ports.list_bookings(self.student)), day)
            self.assertNotIn("ui_prompt", await self.state(1).get_data())
