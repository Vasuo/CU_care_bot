"""Проверки недели 1 без Telegram API и настоящих сервисов."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import Update, Message, Chat, User, CallbackQuery, Document

from bot.main import create_dispatcher, create_adapter, main
from messenger.adapters import TelegramAdapter, CorporateAdapter
from messenger.keyboards import keyboards
from services import settings

TOKEN = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def user_lookup(user_id):
    if user_id == 4:
        return None
    return {"id": user_id, "role": {1: "student", 2: "admin", 3: "specialist"}.get(user_id, "student"),
            "is_active": user_id != 5}


class WeekOne(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = Bot(TOKEN)
        self.bot.session.make_request = AsyncMock(return_value=True)
        self.adapter = TelegramAdapter(TOKEN, bot=self.bot, confirm_timeout=.05)
        self.dp = create_dispatcher(self.adapter)
        self.lookup = patch("services.user_service.UserService.get_by_messenger_id", side_effect=user_lookup)
        self.lookup.start()
        # Тесты UI не должны зависеть от инициализации БД сервисными тестами.
        self.free_slots = patch("services.slot_service.SlotService.list_free", return_value=[])
        self.free_slots.start()
        self.addCleanup(self.free_slots.stop)
        self.counter = 0

    async def asyncTearDown(self):
        self.lookup.stop()
        await self.dp.storage.close()
        await self.adapter.close()

    def state(self, user_id):
        return FSMContext(self.dp.storage, StorageKey(bot_id=self.bot.id, chat_id=user_id, user_id=user_id))

    async def feed(self, user_id=1, text=None, callback=None, document=False, confirm_cancel=True):
        # Alias for clicking the current UI button. Stale-button tests pass
        # the complete callback with an explicit previous token instead.
        if callback == "comment:skip":
            token = (await self.state(user_id).get_data()).get("booking_token")
            if token:
                callback = f"comment:skip:{token}"
        self.counter += 1
        user = User(id=user_id, is_bot=False, first_name="Вова")
        message = Message(message_id=self.counter, date=datetime.now(timezone.utc),
                          chat=Chat(id=user_id, type="private"), from_user=user, text=text,
                          document=Document(file_id="file", file_unique_id="unique") if document else None)
        if callback is None:
            update = Update(update_id=self.counter, message=message)
        else:
            update = Update(update_id=self.counter, callback_query=CallbackQuery(
                id=str(self.counter), from_user=user, chat_instance="test", message=message, data=callback))
        await self.dp.feed_update(self.bot, update)
        # Existing workflow tests exercise the complete cancel interaction.
        # UX tests disable this shortcut to inspect the confirmation screen.
        if confirm_cancel and callback and callback.startswith("booking:cancel:"):
            pending = (await self.state(user_id).get_data()).get("pending_cancel")
            if pending:
                await self.feed(user_id, callback=f"booking:cancel_yes:{pending['id']}:{pending['token']}", confirm_cancel=False)

    def texts(self):
        return [getattr(call.args[1], "text", None) for call in self.bot.session.make_request.call_args_list]

    async def test_access_and_role_menus(self):
        for user_id in (1, 2, 3):
            await self.feed(user_id, "/start")
            self.assertIn("Выберите действие:", self.texts())
        self.assertNotEqual(keyboards.main_menu("student"), keyboards.main_menu("specialist"))
        for user_id in (4, 5):
            await self.feed(user_id, "/start")
            await self.feed(user_id, callback="admin:upload")
        self.assertEqual(self.texts().count("Доступ закрыт."), 4)

    async def test_restart_and_double_tap(self):
        await self.feed(text="старый ответ")
        self.assertIn("сессия прервана, начните заново", self.texts())
        await self.feed(text="/start")
        await asyncio.gather(self.feed(text="Записаться"), self.feed(text="Записаться"))
        self.assertEqual(await self.state(1).get_state(), "student:test")
        self.assertEqual(sum("Опрос отменён" in (t or "") for t in self.texts()), 1)
        await self.feed(callback="action:skip_test")
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        with patch("services.slot_service.SlotService.list_free", return_value=[]):
            # Запись к наставнику отключена: кнопки mentor/all убраны, фильтр — психолог.
            await self.feed(callback="filter:type:psychologist")
        self.assertEqual((await self.state(1).get_data())["type"], "psychologist")
        with patch("services.slot_service.SlotService.list_free", return_value=[]):
            await self.feed(callback="filter:apply")
        self.assertEqual(await self.state(1).get_state(), "student:filters")
        await self.feed(callback="menu:back")
        self.assertIsNone(await self.state(1).get_state())

    async def test_admin_upload_and_role_restriction(self):
        await self.feed(2, "/start")
        await self.feed(2, callback="admin:upload")
        self.assertEqual(await self.state(2).get_state(), "admin:upload")
        async def download(file_id, destination):
            destination.write(b"test upload")
        with patch.object(self.bot, "download", side_effect=download):
            await self.feed(2, document=True)
        self.assertIsNone(await self.state(2).get_state())
        self.assertTrue(any("временно недоступно" in (t or "") for t in self.texts()))
        await self.feed(2, callback="admin:create_slots")
        self.assertEqual(await self.state(2).get_state(), "admin:bulk_create")
        await self.feed(2, "параметры")
        self.assertEqual(await self.state(2).get_state(), "admin:bulk_create")
        await self.feed(1, "/start")
        await self.feed(1, callback="admin:upload")
        self.assertIsNone(await self.state(1).get_state())

    async def test_delivery_and_errors(self):
        self.assertTrue(await self.adapter.send_message(1, "test"))
        self.assertTrue(await self.adapter.edit_message(1, 1, "test"))
        self.bot.session.make_request.side_effect = OSError("offline")
        with self.assertLogs("cunitar.action_log", level="ERROR"):
            self.assertFalse(await self.adapter.send_message(1, "test"))
            self.assertFalse(await self.adapter.edit_message(1, 1, "test"))
        self.bot.session.make_request.side_effect = None
        with patch("handlers.common.show_menu", side_effect=RuntimeError("handler failed")):
            with self.assertLogs("cunitar.handlers", level="ERROR"):
                await self.feed(text="/start")
        await self.feed(text="/start")
        self.assertIn("Выберите действие:", self.texts())

    async def test_confirmation_yes_no_stale_timeout(self):
        await self.feed(text="/start")
        for answer, expected in (("yes", True), ("no", False)):
            task = asyncio.create_task(self.adapter.ask_confirm(1, "Подтвердить?"))
            await asyncio.sleep(0)
            token = self.adapter._confirmations[1][0]
            await self.feed(3, callback=f"confirm:{token}:{answer}")
            self.assertFalse(task.done())
            await self.feed(callback=f"confirm:{token}:{answer}")
            self.assertEqual(await task, expected)
            await self.feed(callback=f"confirm:{token}:{answer}")
            self.assertIn("Подтверждение устарело", self.texts())
        self.assertFalse(await self.adapter.ask_confirm(1, "timeout"))
        self.assertFalse(self.adapter._confirmations)

    async def test_normalize_and_keyboards(self):
        update = Update(update_id=1, message=Message(message_id=10, date=datetime.now(timezone.utc),
                        chat=Chat(id=1, type="private"), from_user=User(id=1, is_bot=False, first_name="V"), text="hello"))
        normalized = self.adapter.normalize_update(update)
        self.assertEqual((normalized.user_id, normalized.text, normalized.message_id), (1, "hello", 10))
        cb = Update(update_id=2, callback_query=CallbackQuery(id="2", from_user=update.message.from_user,
                    chat_instance="test", data="page:2", message=update.message))
        self.assertEqual(self.adapter.normalize_update(cb).callback_data, "page:2")
        for keyboard in (keyboards.confirm_keyboard(), keyboards.filters_keyboard(),
                         keyboards.slots_page_keyboard([{"id": 1}], 1, 2),
                         keyboards.my_bookings_keyboard([{"id": 1}]), keyboards.queue_keyboard(),
                         keyboards.admin_keyboard()):
            callbacks = [b.callback_data for row in keyboard.inline_keyboard for b in row]
            self.assertEqual(len(callbacks), len(set(callbacks)))
            self.assertTrue(all(0 < len(c.encode()) <= 64 for c in callbacks))

    async def test_config_and_scheduler_hooks(self):
        with patch.object(settings, "MESSENGER", "corporate"):
            self.assertIsInstance(create_adapter(), CorporateAdapter)
        with patch.object(settings, "BOT_TOKEN", ""), patch.object(settings, "MESSENGER", "telegram"):
            with self.assertRaisesRegex(ValueError, "BOT_TOKEN"):
                create_adapter()
            with self.assertLogs("cunitar.main", level="ERROR"):
                self.assertEqual(await main(), 1)
        class SchedulerStub:
            def __init__(self):
                self.started = False
                self.stopped = False
            async def start(self):
                self.started = True
            async def stop(self):
                self.stopped = True
        scheduler = SchedulerStub()
        with patch("bot.main.create_scheduler", return_value=scheduler):
            dp = create_dispatcher(self.adapter)
            await dp.emit_startup()
            await dp.emit_shutdown()
            self.assertTrue(scheduler.started)
            self.assertTrue(scheduler.stopped)
            await dp.storage.close()


if __name__ == "__main__":
    unittest.main()
