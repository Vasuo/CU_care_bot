"""UX interactions through Dispatcher, production ports and temporary SQLite."""
import unittest
from dataclasses import replace
from unittest.mock import patch

from bot.main import _init_services, create_dispatcher
from services.booking_service import BookingService
from services.settings import settings
from tests import test_real_ports as support


class UserExperience(unittest.IsolatedAsyncioTestCase):
    feed = support.RealPorts.feed
    state = support.RealPorts.state
    texts = support.RealPorts.texts
    slot = support.RealPorts.slot
    open_slots = support.RealPorts.open_slots
    asyncTearDown = support.RealPorts.asyncTearDown

    async def asyncSetUp(self):
        await support.RealPorts.asyncSetUp(self)
        with patch("bot.main.config", replace(settings, DB_PATH=self.path)):
            deps = _init_services(self.adapter)
        self.addCleanup(deps["database"].close)
        self.ports, self.staff = deps["student_ports"], deps["staff_ports"]
        await self.dp.storage.close()
        self.dp = create_dispatcher(self.adapter, deps=deps)

    def buttons(self):
        markup = self.bot.session.make_request.call_args.args[1].reply_markup
        return [button for line in markup.inline_keyboard for button in line]

    async def test_filters_are_readable_and_edit_current_screen(self):
        self.slot()
        await self.open_slots()
        await self.feed(callback="filter:back")
        await self.feed(callback="filter:type:psychologist")
        await self.feed(callback=f"filter:specialist:{self.sid}")
        labels = [button.text for button in self.buttons()]
        self.assertIn("✓ Психолог", labels)
        self.assertIn("✓ Mentor Name", labels)
        self.assertIn("Любое время", " ".join(labels))
        self.assertFalse(any("all" in label or "next_month" in label for label in labels))
        self.assertEqual(self.bot.session.make_request.call_args.args[1].__api_method__, "editMessageText")

    async def test_comment_back_keeps_filters_and_invalidates_confirmation(self):
        slot = self.slot()
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot}")
        token = (await self.state(1).get_data())["booking_token"]
        await self.feed(callback="comment:back")
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        self.assertNotIn("booking_token", await self.state(1).get_data())
        self.assertEqual(self.ports.list_bookings(self.student), [])

    async def test_cancel_requires_confirmation_and_stale_confirmation_is_rejected(self):
        slot = self.slot()
        bid = BookingService.book(self.student, slot).data["booking_id"]
        await self.feed(text="/start")
        await self.feed(callback=f"booking:cancel:{bid}", confirm_cancel=False)
        pending = (await self.state(1).get_data())["pending_cancel"]
        self.assertEqual(self.bookings.get_by_id(bid)["status"], "booked")
        await self.feed(callback="menu:my_bookings")
        await self.feed(callback=f"booking:cancel_yes:{bid}:{pending['token']}")
        self.assertEqual(self.bookings.get_by_id(bid)["status"], "booked")
        await self.feed(callback=f"booking:cancel:{bid}")
        self.assertEqual(self.bookings.get_by_id(bid)["status"], "cancelled")

    async def test_history_offers_new_time_instead_of_old_slot(self):
        slot = self.slot()
        bid = self.bookings.insert(slot_id=slot, student_id=self.student, status="cancelled")
        await self.feed(text="/start")
        await self.feed(text="Мои записи")
        self.assertTrue(any("пока нет предстоящих" in (text or "") for text in self.texts()))
        await self.feed(callback="booking:history")
        self.assertTrue(any("Отменено" in (text or "") for text in self.texts()))
        self.assertIn(f"booking:new:{bid}", [b.callback_data for b in self.buttons()])
        self.assertFalse(any(b.callback_data.startswith("booking:retry:") for b in self.buttons()))
        await self.feed(callback=f"booking:new:{bid}")
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        self.assertEqual((await self.state(1).get_data())["type"], "psychologist")
        self.assertEqual(self.bookings.list_active_by_slot(slot), [])

    async def test_specialist_wizard_previews_before_saving(self):
        await self.feed(3, "/start")
        await self.feed(3, callback="staff:create")
        await self.feed(3, "2035-12-01 12:00")
        await self.feed(3, "2035-12-01 13:00")
        self.assertEqual(self.staff.list_slots(self.sid), [])
        token = (await self.state(3).get_data())["save_token"]
        await self.feed(3, callback=f"staff:save:{token}")
        self.assertEqual(len(self.staff.list_slots(self.sid)), 1)
        await self.feed(3, callback="staff:create")
        await self.feed(3, callback=f"staff:save:{token}")
        self.assertEqual(len(self.staff.list_slots(self.sid)), 1)

    async def test_admin_bulk_wizard_selects_name_and_previews(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        self.assertIn("Mentor Name", [b.text for b in self.buttons()])
        await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
        for value in ("2035-12-03", "2035-12-03", "10:00", "12:00", "60", "1,2,3,4,5,6,7"):
            await self.feed(2, value)
        self.assertEqual(self.staff.list_slots(self.sid), [])
        token = (await self.state(2).get_data())["bulk_token"]
        await self.feed(2, callback=f"admin:bulk_save:{token}")
        self.assertEqual(len(self.staff.list_slots(self.sid)), 2)

    async def test_report_preset_and_csv_template(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:reports")
        await self.feed(2, callback="admin:report:attendance")
        self.assertIn("admin:period:7", [b.callback_data for b in self.buttons()])
        await self.feed(2, callback="admin:period:7")
        methods = [call.args[1].__api_method__ for call in self.bot.session.make_request.call_args_list]
        self.assertIn("sendDocument", methods)
        await self.feed(2, callback="admin:upload")
        await self.feed(2, callback="admin:template")
        documents = [call.args[1].document for call in self.bot.session.make_request.call_args_list if call.args[1].__api_method__ == "sendDocument"]
        self.assertEqual(documents[-1].filename, "users_template.csv")

    async def test_offered_queue_has_human_status_without_none_position(self):
        from messenger.student_view import render
        text = render("queue_row", {"start_at": "2035-12-01T09:00:00Z", "specialist": "Name", "specialist_type": "mentor", "status": "offered", "position": None})
        self.assertIn("Предложено место", text)
        self.assertNotIn("None", text)

    async def test_type_change_resets_incompatible_specialist(self):
        self.slot()
        await self.open_slots()
        await self.feed(callback=f"filter:specialist:{self.sid}")
        await self.feed(callback="filter:type:psychologist")
        self.assertEqual((await self.state(1).get_data())["specialist"], "all")

    async def test_unexpected_failure_is_visible_to_user(self):
        slot = self.slot()
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot}")
        with patch("handlers.student.BookingService.book", side_effect=OSError("test failure")), \
                self.assertLogs("cunitar.handlers", level="ERROR"):
            await self.feed(callback="comment:skip")
        self.assertTrue(any("Не удалось выполнить действие" in (text or "") for text in self.texts()))

    async def test_bulk_rejects_invalid_dates_and_times_on_the_current_step(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
        await self.feed(2, "2035-12-03")
        for invalid in ("2035-12-01", "2037-12-03"):
            await self.feed(2, invalid)
            self.assertEqual((await self.state(2).get_data())["bulk_fields"], [str(self.sid), "2035-12-03"])
            self.assertIn("Шаг 2 из 6", self.texts()[-1])
        await self.feed(2, "2035-12-03")
        await self.feed(2, "10:00+03:00")
        self.assertIn("Шаг 3 из 6", self.texts()[-1])
        await self.feed(2, "10:00")
        for invalid in ("09:00", "10:00", "12:00+03:00"):
            await self.feed(2, invalid)
            self.assertEqual(len((await self.state(2).get_data())["bulk_fields"]), 4)
            self.assertIn("Шаг 4 из 6", self.texts()[-1])
        for value in ("12:00", "60", "1,2,3,4,5,6,7"):
            await self.feed(2, value)
        token = (await self.state(2).get_data())["bulk_token"]
        await self.feed(2, callback=f"admin:bulk_save:{token}")
        self.assertEqual(len(self.staff.list_slots(self.sid)), 2)

    async def test_bulk_back_preserves_previous_answers_and_rejects_stale_buttons(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
        await self.feed(2, "2035-12-03")
        back = next(b.callback_data for b in self.buttons() if b.text == "Назад")
        await self.feed(2, callback=back)
        self.assertEqual((await self.state(2).get_data())["bulk_fields"], [str(self.sid)])
        await self.feed(2, "2035-12-04")
        await self.feed(2, callback=back)
        self.assertEqual((await self.state(2).get_data())["bulk_fields"], [str(self.sid), "2035-12-04"])
        for value in ("2035-12-04", "10:00", "12:00", "60", "1,2,3,4,5,6,7"):
            await self.feed(2, value)
        data = await self.state(2).get_data()
        await self.feed(2, callback=f"admin:bulk_back:{data['bulk_step_token']}")
        self.assertEqual((await self.state(2).get_data())["bulk_fields"], data["bulk_fields"][:-1])
        await self.feed(2, callback=f"admin:bulk_save:{data['bulk_token']}")
        self.assertEqual(self.staff.list_slots(self.sid), [])
        await self.feed(2, "1,2,3,4,5,6,7")
        token = (await self.state(2).get_data())["bulk_token"]
        await self.feed(2, callback=f"admin:bulk_save:{token}")
        self.assertEqual(len(self.staff.list_slots(self.sid)), 2)

    async def test_invalid_specialist_correction_invalidates_previous_preview(self):
        await self.feed(3, "/start")
        await self.feed(3, callback="staff:create")
        await self.feed(3, "2035-12-01 12:00")
        for invalid in ("2035-12-01 11:00", "ошибка", "неверно;неверно"):
            await self.feed(3, "2035-12-01 13:00")
            token = (await self.state(3).get_data())["save_token"]
            await self.feed(3, invalid)
            await self.feed(3, callback=f"staff:save:{token}")
            self.assertEqual(self.staff.list_slots(self.sid), [])
            self.assertEqual(await self.state(3).get_state(), "specialist:slot_form")
        await self.feed(3, "2035-12-01 14:00")
        token = (await self.state(3).get_data())["save_token"]
        await self.feed(3, callback=f"staff:save:{token}")
        rows = self.staff.list_slots(self.sid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["end_at"].hour, 14)

    async def test_invalid_specialist_edit_does_not_save_previous_preview(self):
        slot = self.slot()
        original = self.staff.list_slots(self.sid)[0]
        await self.feed(3, "/start")
        await self.feed(3, callback=f"staff:edit:{slot}")
        await self.feed(3, "2035-12-01 14:00")
        await self.feed(3, "2035-12-01 15:00")
        token = (await self.state(3).get_data())["save_token"]
        await self.feed(3, "2035-12-01 13:00")
        await self.feed(3, callback=f"staff:save:{token}")
        self.assertEqual(self.staff.list_slots(self.sid)[0], original)
        await self.feed(3, "2035-12-01 16:00")
        token = (await self.state(3).get_data())["save_token"]
        await self.feed(3, callback=f"staff:save:{token}")
        self.assertEqual(self.staff.list_slots(self.sid)[0]["end_at"].hour, 16)

    async def test_type_filters_specialists_and_rejects_old_incompatible_choice(self):
        self.slot()
        user = self.users.create("6", "specialist", "Psychologist Name")
        sid = self.specialists.create(user, "psychologist")
        available = self.slot(2, specialist_id=sid)
        await self.open_slots()
        await self.feed(callback="filter:type:psychologist")
        actions = [b.callback_data for b in self.buttons()]
        # Оба специалиста теперь психологи: фильтр типа не скрывает никого из них.
        self.assertIn(f"filter:specialist:{sid}", actions)
        self.assertIn(f"filter:specialist:{self.sid}", actions)
        await self.feed(callback=f"filter:specialist:{sid}")
        await self.feed(callback="filter:apply")
        self.assertEqual((await self.state(1).get_data())["visible_slots"], [available])
        # Кнопки mentor/all удалены: старые колбэки отклоняются, состояние не меняется.
        for stale in ("filter:type:mentor", "filter:type:all"):
            await self.feed(callback=stale)
        self.assertEqual((await self.state(1).get_data())["type"], "psychologist")

    async def test_past_active_bookings_offer_new_time_in_history(self):
        past_ids = []
        for day, status in ((1, "booked"), (2, "confirmed")):
            slot = self.slots.create(self.sid, f"2020-12-{day:02d}T09:00:00+00:00",
                                     f"2020-12-{day:02d}T10:00:00+00:00", self.specialist_user, "booked")
            past_ids.append(self.bookings.insert(slot_id=slot, student_id=self.student, status=status))
        upcoming = BookingService.book(self.student, self.slot()).data["booking_id"]
        await self.feed(text="/start")
        await self.feed(callback="menu:my_bookings")
        self.assertIn(f"booking:cancel:{upcoming}", [b.callback_data for b in self.buttons()])
        await self.feed(callback="booking:history")
        actions = [b.callback_data for b in self.buttons()]
        for bid in past_ids:
            self.assertIn(f"booking:new:{bid}", actions)
            self.assertNotIn(f"booking:cancel:{bid}", actions)
        await self.feed(callback=f"booking:new:{past_ids[0]}")
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        self.assertEqual(len(self.ports.list_bookings(self.student)), 3)

    async def test_bulk_rejects_weekdays_missing_in_date_range(self):
        # 2035-12-01 (суббота) — 2035-12-02 (воскресенье): будней 1..5 нет.
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
        for value in ("2035-12-01", "2035-12-02", "10:00", "12:00", "60"):
            await self.feed(2, value)
        token = (await self.state(2).get_data())["bulk_step_token"]
        await self.feed(2, callback=f"admin:bulk_days:{token}:weekdays")
        self.assertIn("нет ни одного из указанных дней недели", self.texts()[-1])
        self.assertEqual(len((await self.state(2).get_data())["bulk_fields"]), 6)

        await self.feed(2, "1,3")
        self.assertIn("нет ни одного из указанных дней недели", self.texts()[-1])
        self.assertEqual(len((await self.state(2).get_data())["bulk_fields"]), 6)

        # Суббота (6) в этом диапазоне есть — переходим к предпросмотру.
        await self.feed(2, "6")
        self.assertEqual(len((await self.state(2).get_data())["bulk_fields"]), 7)
        save_token = (await self.state(2).get_data())["bulk_token"]
        await self.feed(2, callback=f"admin:bulk_save:{save_token}")
        self.assertEqual(len(self.staff.list_slots(self.sid)), 2)
        self.assertIn("Создано: 2 из 2 слотов.", self.texts()[-1])

    async def test_bulk_conflict_and_zero_slot_messages_are_clear(self):
        from messenger.staff_view import render
        self.assertEqual(render("CONFLICT"), "Пересечение с уже существующим слотом.")
        self.assertIn("По заданным параметрам не сформировано ни одного слота",
                      render("bulk_result", {"created": 0, "total": 0}))
        self.assertEqual(render("bulk_result", {"created": 108, "total": 120}),
                         "Создано: 108 из 120 слотов. Пропущено: 12.")

    async def test_queue_accept_offered_books_slot_and_protects_comment_menu_text(self):
        from services.waitlist_service import WaitlistService
        slot = self.slot()
        other_student = self.users.create(1002, "student", "Other Student")
        self.assertEqual(BookingService.book(other_student, slot).code, "BOOKED")
        self.assertEqual(WaitlistService.join(slot, self.student).code, "WAITLIST_JOINED")
        booking = self.bookings.get_active_by_student(other_student, slot)
        self.assertEqual(BookingService.cancel(other_student, booking["id"]).code, "OK")
        self.assertEqual(WaitlistService.offer_next(slot).code, "OK")

        await self.feed(text="/start")
        await self.feed(callback="menu:queue")
        self.assertIn(f"queue:accept:{slot}", [b.callback_data for b in self.buttons()])
        await self.feed(callback=f"queue:accept:{slot}")
        self.assertEqual(len(self.ports.list_bookings(self.student)), 1)
        self.assertEqual(self.ports.list_queue(self.student), [])

        # Текст «Записаться» на шаге комментария не должен записывать с таким комментарием.
        slot2 = self.slot(2)
        await self.open_slots()
        await self.feed(callback=f"slot:select:{slot2}")
        await self.feed(text="Записаться")
        self.assertEqual(len(self.ports.list_bookings(self.student)), 1)

    async def test_specialist_close_booked_slot_and_reject_past_time(self):
        slot = self.slot()
        self.assertEqual(BookingService.book(self.student, slot).code, "BOOKED")
        await self.feed(3, "/start")
        await self.feed(3, text="Мои слоты")
        self.assertIn(f"staff:close:{slot}", [b.callback_data for b in self.buttons()])
        await self.feed(3, callback=f"staff:close:{slot}")
        close_cb = next(b.callback_data for b in self.buttons() if b.callback_data.startswith(f"staff:close_yes:{slot}:"))
        await self.feed(3, callback=close_cb)
        self.assertEqual(self.slots.get_by_id(slot)["status"], "closed")

        # Прошедшее время отклоняется на форме с явным сообщением.
        await self.feed(3, callback="staff:create")
        await self.feed(3, "2020-01-01 10:00")
        await self.feed(3, "2020-01-01 11:00")
        self.assertIn("в прошлое", self.texts()[-1])
        self.assertIsNone((await self.state(3).get_data()).get("draft_start"))

    async def test_bulk_rejects_duration_larger_than_interval(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        await self.feed(2, callback=f"admin:bulk_specialist:{self.sid}")
        for value in ("2035-12-03", "2035-12-03", "10:00", "10:30", "60"):
            await self.feed(2, value)
        self.assertIn("больше рабочего интервала", self.texts()[-1])
        self.assertEqual(len((await self.state(2).get_data())["bulk_fields"]), 5)

    async def test_menu_transitions_edit_message_instead_of_sending_new(self):
        await self.feed(2, "/start")
        for cb in ("admin:reports", "admin:report:attendance", "menu:back", "admin:users", "menu:back"):
            await self.feed(2, callback=cb)
            self.assertEqual(self.bot.session.make_request.call_args.args[1].__api_method__, "editMessageText")
