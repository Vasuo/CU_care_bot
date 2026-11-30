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


def create_dispatcher(adapter, deps=None, student_ports=None, staff_ports=None):
    dp = Dispatcher(storage=MemoryStorage())          # убрать adapter=
    dp["adapter"] = adapter                            # ← workflow_data
    middleware = common.ActionMiddleware()
    dp.message.outer_middleware(middleware)
    dp.callback_query.outer_middleware(middleware)
    for module in (common, student, specialist, admin):
        ports = student_ports if module is student else staff_ports
        dp.include_router(module.create_router() if module is common else module.create_router(ports))
    dp.include_router(common.create_fallback_router())
    scheduler = create_scheduler(settings.BOT_TOKEN, deps=deps)
    dp.startup.register(scheduler.start)
    dp.shutdown.register(scheduler.stop)
    return dp


def _init_services(adapter):
    """Поднять БД, репозитории и сервисы. Возвращает deps для scheduler."""
    from db.database import Database, init_db, connection as db_connection
    from db.repo_users import RepoUsers
    from db.repo_slots import RepoSlots
    from db.repo_bookings import RepoBookings
    from db.repo_waitlist import RepoWaitlist
    from db.repo_logs import RepoLogs
    from db.seed_admin import seed_admins
    from services.user_service import UserService
    from services.booking_service import BookingService
    from services.slot_service import SlotService
    from services.waitlist_service import WaitlistService
    from core.lists import ListService
    from core.reports import ReportService
    from db.repo_specialists import SpecialistRepository
    from handlers.staff_ports import StaffPorts
    from handlers.student_ports import StudentPorts

    init_db(settings.DB_PATH)
    try:
        seed_admins(db_path=settings.DB_PATH)
    except Exception:
        logger.exception("seed_admins failed")

    db = Database(settings.DB_PATH)
    repo_users = RepoUsers(db)
    repo_slots = RepoSlots(db)
    repo_bookings = RepoBookings(db)
    repo_waitlist = RepoWaitlist(db)
    repo_logs = RepoLogs(db)
    repo_specialists = SpecialistRepository(db)

    list_service = ListService(
        repo_users, repo_specialists, repo_logs,
        uploads_dir="uploads",
        conn_factory=lambda: db_connection(settings.DB_PATH),
    )
    report_service = ReportService(
        conn_factory=lambda: db_connection(settings.DB_PATH),
        reports_dir="reports",
    )
    staff_ports = StaffPorts(
        list_service=list_service,
        report_service=report_service,
        user_service=UserService,
        repo_users=repo_users,
        repo_specialists=repo_specialists,
        repo_slots=repo_slots,
        db_path=settings.DB_PATH,
    )
    student_ports = StudentPorts(
        repo_bookings=repo_bookings,
        repo_waitlist=repo_waitlist,
        repo_slots=repo_slots,
        waitlist_service=WaitlistService,
        booking_service=BookingService,
    )

    UserService.init(db)
    BookingService.init(repo_slots, repo_bookings,
                        close_before_min=settings.CLOSE_BEFORE_MIN)
    SlotService.init(repo_slots, repo_bookings, repo_users=repo_users,
                     tz=settings.TZ, notify=adapter.send_message)
    WaitlistService.init(repo_slots, repo_waitlist,
                         offer_timeout_min=settings.OFFER_TIMEOUT_MIN,
                         repo_bookings=repo_bookings,
                         notify=adapter.send_message)

    return {
        "database": db,
        "repo_users": repo_users,
        "repo_slots": repo_slots,
        "repo_bookings": repo_bookings,
        "repo_waitlist": repo_waitlist,
        "repo_logs": repo_logs,
        "repo_specialists": repo_specialists,
        "list_service": list_service,
        "report_service": report_service,
        "staff_ports": staff_ports,
        "student_ports": student_ports,
        "user_service": UserService,
        "booking_service": BookingService,
        "slot_service": SlotService,
        "waitlist_service": WaitlistService,
        "adapter": adapter,
        "settings": settings,
    }


async def main() -> int:
    adapter = None
    dp = None
    try:
        adapter = create_adapter()
        if isinstance(adapter, CorporateAdapter):
            logger.warning("CorporateAdapter — заглушка Льва; корпоративный запуск ещё не подключён")
            return 1
        deps = _init_services(adapter)
        dp = create_dispatcher(adapter, deps=deps,
                       student_ports=deps["student_ports"],
                       staff_ports=deps["staff_ports"])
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
