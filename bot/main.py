"""
Точка входа бота.
Неделя 1 (Владимир): запуск бота.

Требования:
- Инициализация Bot, Dispatcher (aiogram 3.x), MemoryStorage для FSM.
- Выбор адаптера по settings.MESSENGER: telegram -> TelegramAdapter,
  corporate -> CorporateAdapter (заглушка Льва).
- Регистрация handlers: common (guard), student, specialist, admin.
- Запуск scheduler (Кирилл) — хук после старта.
- Логирование в utils/logging.py (уровень из LOG_LEVEL).
- try/except на верхнем уровне: ошибка handler'а логируется, бот не падает.

Готово когда: бот стартует, отвечает на /start, при отсутствии BOT_TOKEN —
внятная ошибка (из config Васко).
"""

from __future__ import annotations

import asyncio
import logging
import sys

import aiogram

from messenger.adapters import TelegramAdapter
from services.scheduler_service import Scheduler, create_scheduler
from services.settings import BOT_TOKEN, LOG_LEVEL, MESSENGER
from utils.logging import get_logger

logger = get_logger("cunitar.main")


# ================= ================

async def main() -> int:
    """Точка входа. try/except на верхнем уровне — бот не падает."""
    try:
        # 1. Логирование
        logging.basicConfig(
            level=LOG_LEVEL,
            format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        logger.info("starting bot (messenger=%s, log_level=%s)", MESSENGER, LOG_LEVEL)

        # 2. Внятная ошибка, если нет токена
        if not BOT_TOKEN or BOT_TOKEN == "0000000000:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA":
            logger.error("BOT_TOKEN not configured — set a real token in services/settings.py")
            sys.exit(1)

        # 3. Выбор адаптера
        adapter = None
        if MESSENGER == "telegram":
            adapter = TelegramAdapter(bot_token=BOT_TOKEN)
            logger.info("using TelegramAdapter")
        elif MESSENGER == "corporate":
            adapter = None  # TODO (Лев): CorporateAdapter(config=...)
            logger.warning("using CorporateAdapter — ЗАГЛУШКА (Лев, неделя 4)")
        else:
            logger.error("unsupported MESSENGER=%s", MESSENGER)
            sys.exit(1)

        # 4. Dispatcher + MemoryStorage (FSM)
        from aiogram import Dispatcher
        from aiogram.fsm.storage.memory import MemoryStorage

        storage = MemoryStorage()
        dp = Dispatcher(storage=storage)

        # 5. Регистрация handlers: common (guard), student, specialist, admin
        from .handlers import common, student, specialist, admin

        for h in (common, student, specialist, admin):
            dp.include_router(h.router)

        # 6. Хук после старта — scheduler (Кирилл)
        scheduler = create_scheduler(BOT_TOKEN)
        await scheduler.start()
        logger.info("scheduler (Кирилл) started")

        # 7. Запуск polling'а
        logger.info("polling started")
        await dp.start_polling(adapter.bot)

    except Exception as e:
        # Ошибка handler'а логируется — бот не падает (нижний уровень try)
        logger.exception("unhandled exception in bot entrypoint: %s", repr(e))
        return 1
    finally:
        logger.info("bot entrypoint finished")

    return 0


if __name__ == "__main__":
    result = asyncio.run(main())
    sys.exit(result)
