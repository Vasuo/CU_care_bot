"""Запуск Telegram-бота, часть Вовы за неделю 1."""
import asyncio
import sys

from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import common, student, specialist, admin
from messenger.adapters import TelegramAdapter, CorporateAdapter
from services import settings
from services.scheduler_service import create_scheduler
from utils.logging import get_logger

logger = get_logger("cunitar.main")


def create_adapter():
    if settings.MESSENGER == "corporate":
        return CorporateAdapter()
    if settings.MESSENGER != "telegram":
        raise ValueError(f"Неизвестный MESSENGER: {settings.MESSENGER}")
    if not settings.BOT_TOKEN or settings.BOT_TOKEN == "0000000000:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA":
        raise ValueError("BOT_TOKEN не настроен: укажите токен в конфигурации Васко (services/settings.py)")
    return TelegramAdapter(settings.BOT_TOKEN)


def create_dispatcher(adapter):
    dp = Dispatcher(storage=MemoryStorage(), adapter=adapter)
    middleware = common.ActionMiddleware()
    dp.message.outer_middleware(middleware)
    dp.callback_query.outer_middleware(middleware)
    for module in (common, student, specialist, admin):
        dp.include_router(module.create_router())
    dp.include_router(common.create_fallback_router())
    scheduler = create_scheduler(settings.BOT_TOKEN)
    dp.startup.register(scheduler.start)
    dp.shutdown.register(scheduler.stop)
    return dp


async def main() -> int:
    adapter = None
    dp = None
    try:
        adapter = create_adapter()
        if isinstance(adapter, CorporateAdapter):
            logger.warning("CorporateAdapter — заглушка Льва; корпоративный запуск ещё не подключён")
            return 1
        dp = create_dispatcher(adapter)
        await dp.start_polling(adapter.bot, close_bot_session=False)
        return 0
    except Exception:
        logger.exception("Ошибка запуска бота")
        return 1
    finally:
        if dp:
            await dp.storage.close()
        if isinstance(adapter, TelegramAdapter):
            await adapter.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
