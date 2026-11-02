"""Каркас FSM Вовы. Импорт/создание в сервисах других участников не реализованы."""
from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from handlers.states import admin
from handlers.common import show_menu


def create_router():
    router = Router(name="admin")
    router.message.filter(F.from_user.id.func(is_admin))
    router.callback_query.filter(F.from_user.id.func(is_admin))

    @router.callback_query(F.data == "admin:upload")
    async def upload(callback: CallbackQuery, state):
        await state.set_state(admin.upload)
        await callback.answer()
        await callback.message.answer("Отправьте файл")

    @router.message(admin.upload, F.document)
    async def document(message: Message, state):
        await show_menu(message, state, "ЗАГЛУШКА: обработка файла Васко/Кириллом не подключена")

    @router.message(admin.upload)
    async def wait_file(message: Message):
        await message.answer("Отправьте файл")

    @router.callback_query(F.data == "admin:create_slots")
    async def bulk(callback: CallbackQuery, state):
        await state.set_state(admin.bulk_create)
        await callback.answer()
        await callback.message.answer("Отправьте параметры слотов (обработка — заглушка недели 3)")

    @router.message(admin.bulk_create)
    async def bulk_data(message: Message, state):
        await show_menu(message, state, "ЗАГЛУШКА недели 3: создание слотов не подключено")

    @router.callback_query(F.data.in_({"admin:reports", "admin:users"}))
    async def stub(callback: CallbackQuery, state):
        await state.clear()
        await callback.answer("ЗАГЛУШКА недели 3")

    return router


def is_admin(user_id):
    from services.user_service import UserService
    user = UserService.get_by_messenger_id(user_id)
    return bool(user and user.get("role") == "admin")
