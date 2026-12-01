import asyncio
import unittest
from unittest.mock import patch
from tests import test_week1 as support
from bot.main import create_dispatcher
from handlers.staff_ports import StaffPorts
from handlers.admin import UploadBuffer, MAX_UPLOAD, bulk_template
from handlers.specialist import interval
from messenger.staff_view import render
from services.results import Codes, Result
from handlers.common import guard
from aiogram.types import User


class SlotInputParsing(unittest.TestCase):
    def test_multiline_and_legacy_intervals_match(self):
        expected = interval("2030-12-02 10:00;2030-12-02 11:00")
        for separator in ("\n", "\r\n"):
            with self.subTest(separator=separator):
                actual = interval(separator.join(("2030-12-02 10:00", "2030-12-02 11:00")))
                self.assertEqual(actual, expected)
                self.assertIsNotNone(actual[0].tzinfo)

    def test_multiline_and_legacy_bulk_match(self):
        fields = ("99", "2030-12-02", "2030-12-06", "10:00", "12:00", "60", "1,2,3,4,5")
        expected = bulk_template(";".join(fields), 2)
        for separator in ("\n", "\r\n"):
            with self.subTest(separator=separator):
                self.assertEqual(bulk_template(separator.join(fields), 2), expected)

    def test_empty_or_extra_fields_are_rejected(self):
        for text in ("2030-12-02 10:00\n\n2030-12-02 11:00", "2030-12-02 10:00\n", "bad\ndate"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                interval(text)
        for text in ("99\n2030-12-02\n2030-12-06\n10:00\n12:00\n\n1", "99\n2030-12-02\n2030-12-06\n10:00\n12:00\n60\n1\nextra"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                bulk_template(text, 2)


class Ports(StaffPorts):
    def __init__(self):
        self.rows = [{"id": 10, "specialist_id": 99, "start_at": "2030-12-01T10:00:00+00:00",
                      "end_at": "2030-12-01T11:00:00+00:00", "status": "free"}]
        self.imports = []
    def specialist_id(self, user_id):
        assert user_id == 3
        return 99
    def list_slots(self, specialist_id):
        assert specialist_id == 99
        return self.rows
    def import_lists(self, actor_id, filename, content):
        self.imports.append((actor_id, filename, content))
        return Result(Codes.UPLOAD_SUCCESS, {"added": 2, "updated": 0, "errors": 0})
    def list_admins(self, actor_id):
        return [{"id": 2, "full_name": "Администратор"}]


class StaffWorkflows(unittest.IsolatedAsyncioTestCase):
    feed = support.WeekOne.feed
    texts = support.WeekOne.texts
    state = support.WeekOne.state
    asyncTearDown = support.WeekOne.asyncTearDown

    async def asyncSetUp(self):
        await support.WeekOne.asyncSetUp(self)
        await self.dp.storage.close()
        # active_usernames нужен фильтру Command нового aiogram (validate_mention -> bot.usernames());
        # в старых версиях это обычное поле модели, в новых — extra-поле (extra="allow").
        self.bot._me = User(id=self.bot.id, is_bot=True, first_name="Bot",
                            username="care_bot", active_usernames=[])
        self.ports = Ports()
        self.dp = create_dispatcher(self.adapter, staff_ports=self.ports)

    async def test_create_uses_specialist_id_and_single_submit(self):
        await self.feed(3, "/start")
        await self.feed(3, "Мои слоты")
        await self.feed(3, callback="staff:create")
        await self.feed(3, "плохая дата")
        self.assertEqual(await self.state(3).get_state(), "specialist:slot_form")
        self.assertTrue(any(render("datetime_error") in (text or "") for text in self.texts()))
        with patch("handlers.specialist.SlotService.create", return_value=Result(Codes.OK)) as create:
            await asyncio.gather(self.feed(3, "2030-12-02 10:00\n2030-12-02 11:00"), self.feed(3, "2030-12-02 10:00\n2030-12-02 11:00"))
            create.assert_called_once()
            self.assertEqual(create.call_args.args[0], 99)
            self.assertEqual(create.call_args.kwargs["created_by"], 3)
            self.assertIsNotNone(create.call_args.args[1].tzinfo)
        self.assertIsNone(await self.state(3).get_state())

    async def test_foreign_slot_cannot_be_edited_or_deleted(self):
        await self.feed(3, "/start")
        with patch("handlers.specialist.SlotService.edit") as edit, patch("handlers.specialist.SlotService.delete") as delete:
            for action in ("edit", "delete"):
                await self.feed(3, callback=f"staff:{action}:999")
            edit.assert_not_called()
            delete.assert_not_called()
        self.assertIn("Действие недоступно.", self.texts())

    async def test_edit_rechecks_ownership_on_submit(self):
        await self.feed(3, "/start")
        await self.feed(3, callback="staff:edit:10")
        self.ports.rows[0]["specialist_id"] = 77
        with patch("handlers.specialist.SlotService.edit") as edit:
            await self.feed(3, "2030-12-02 10:00\n2030-12-02 11:00")
            edit.assert_not_called()
        self.assertIsNone(await self.state(3).get_state())

    async def test_delete_and_refresh(self):
        await self.feed(3, "/start")
        def delete(*args):
            self.ports.rows = []
            return Result(Codes.OK)
        with patch("handlers.specialist.SlotService.delete", side_effect=delete) as call:
            await self.feed(3, callback="staff:delete:10")
            call.assert_not_called()
            pending = (await self.state(3).get_data())["pending_delete"]
            callback = f"staff:delete_yes:10:{pending['token']}"
            await self.feed(3, callback=callback)
            await self.feed(3, callback=callback)
            call.assert_called_once_with(10)
        self.assertTrue(any("Список пуст" in (t or "") for t in self.texts()))

    async def test_bulk_and_double_submit(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        await self.feed(2, "неверный шаблон")
        self.assertEqual(await self.state(2).get_state(), "admin:bulk_create")
        self.assertTrue(any(render("bulk_format_error") in (text or "") for text in self.texts()))
        text = "99\n2030-12-01\n2030-12-03\n10:00\n12:00\n60\n1,2,3,4,5,6,7"
        with patch("handlers.admin.SlotService.bulk_create", return_value=[Result(Codes.OK), Result(Codes.INVALID)]) as bulk:
            await asyncio.gather(self.feed(2, text), self.feed(2, text))
            bulk.assert_called_once()
            template = bulk.call_args.args[0]
            self.assertEqual((template.specialist_id, template.created_by), (99, 2))
            self.assertEqual(template.weekdays, tuple(range(7)))
        self.assertTrue(any("Создано: 1" in (t or "") for t in self.texts()))

    async def test_upload_bytes_and_duplicate_document(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:upload")
        async def download(file_id, destination):
            await asyncio.sleep(0)  # Оба update успевают прочитать FSM до пользовательской блокировки.
            destination.write(b"payload")
        with patch.object(self.bot, "download", side_effect=download) as call:
            await asyncio.gather(self.feed(2, document=True), self.feed(2, document=True))
            call.assert_called_once()
        self.assertEqual(self.ports.imports, [(2, None, b"payload")])
        self.assertIsNone(await self.state(2).get_state())
        self.assertIn("Загрузка завершена: добавлено 2, обновлено 0, ошибок 0.", self.texts())
        with UploadBuffer() as buffer:
            with self.assertRaises(ValueError):
                buffer.write(b"x" * (MAX_UPLOAD + 1))

    async def test_upload_network_failure(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:upload")
        with patch.object(self.bot, "download", side_effect=OSError("offline")):
            with self.assertLogs("handlers.admin", level="ERROR"):
                await self.feed(2, document=True)
        self.assertFalse(self.ports.imports)
        self.assertIsNone(await self.state(2).get_state())
        self.assertIn("Загрузка не удалась.", self.texts())

    async def test_admins_command_during_upload_and_permissions(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:upload")
        with patch("handlers.common.guard", wraps=guard) as check:
            await self.feed(2, "/admins@care_bot")
            check.assert_awaited_with(2, "admins")
        self.assertIn("Администраторы:\n2 · Администратор", self.texts())
        self.assertIsNone(await self.state(2).get_state())
        for user_id in (1, 3):
            await self.feed(user_id, "/start")
            with patch.object(self.ports, "list_admins") as admins:
                await self.feed(user_id, "/admins")
                admins.assert_not_called()
            with patch("handlers.admin.SlotService.bulk_create") as bulk:
                await self.feed(user_id, callback="admin:create_slots")
                bulk.assert_not_called()

    async def test_stub_is_explicit(self):
        await self.feed(2, "/start")
        with patch.object(self.ports, "list_admins", side_effect=NotImplementedError):
            with self.assertLogs("cunitar.handlers", level="WARNING"):
                await self.feed(2, "/admins")
        self.assertTrue(any("временно недоступно" in (t or "") for t in self.texts()))

    async def test_edit_happy_path_and_guard_action(self):
        await self.feed(3, "/start")
        await self.feed(3, callback="staff:edit:10")
        with patch("handlers.common.guard", wraps=guard) as check, patch("handlers.specialist.SlotService.edit", return_value=Result(Codes.OK)) as edit:
            await self.feed(3, "2030-12-02 10:00\n2030-12-02 11:00")
            edit.assert_called_once()
            self.assertEqual(edit.call_args.args[0], 10)
            check.assert_awaited_with(3, "slot_edit")
        self.assertIsNone(await self.state(3).get_state())

    async def test_staff_callbacks_denied_for_student(self):
        await self.feed(1, "/start")
        with patch("handlers.specialist.SlotService.delete") as delete:
            for callback in ("staff:create", "staff:edit:10", "staff:delete:10"):
                await self.feed(1, callback=callback)
            delete.assert_not_called()
        self.assertIsNone(await self.state(1).get_state())

    async def test_upload_actual_size_limit_cannot_be_bypassed(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:upload")
        async def download(file_id, destination):
            destination.write(b"x" * (MAX_UPLOAD + 1))
        with patch.object(self.bot, "download", side_effect=download):
            with self.assertLogs("handlers.admin", level="ERROR"):
                await self.feed(2, document=True)
        self.assertFalse(self.ports.imports)
        self.assertIn("Загрузка не удалась.", self.texts())

    async def test_bulk_rejects_huge_range_before_service(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:create_slots")
        with patch("handlers.admin.SlotService.bulk_create") as bulk:
            await self.feed(2, "99;2030-01-01;2099-01-01;10:00;12:00;60;1")
            bulk.assert_not_called()
        self.assertEqual(await self.state(2).get_state(), "admin:bulk_create")
