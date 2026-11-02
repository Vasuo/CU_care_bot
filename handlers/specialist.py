"""Заглушки сценариев специалиста Вовы (неделя 3)."""
from aiogram import F, Router
from services.user_service import UserService


def create_router():
    router = Router(name="specialist")

    @router.message(F.text == "Мои слоты")
    async def slots(message, state):
        user = UserService.get_by_messenger_id(message.from_user.id)
        await state.clear()
        if user and user.get("role") == "specialist":
            await message.answer("ЗАГЛУШКА недели 3: слоты специалиста")
        else:
            await message.answer("доступ закрыт")

    return router
