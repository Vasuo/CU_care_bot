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
        await self.feed(callback="filter:type:mentor")
        await self.feed(callback=f"filter:specialist:{self.sid}")
        labels = [button.text for button in self.buttons()]
        self.assertIn("✓ Наставник", labels)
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
        self.assertEqual((await self.state(1).get_data())["type"], "mentor")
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
