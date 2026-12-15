"""Запуск Telegram-бота, часть Вовы за неделю 1."""
import asyncio
import sys
import os

from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import common, student, specialist, admin
from messenger.adapters import TelegramAdapter, CorporateAdapter
from services import settings
from services.settings import settings as config
from services.scheduler_service import create_scheduler
from utils.logging import get_logger

logger = get_logger("cunitar.main")


def _active_time_ids() -> list[str]:
    """Time ID активных пользователей из БД — для поллинга без рестарта."""
    import sqlite3
    path = os.environ.get("DB_PATH", "data/time.db")
    try:
        with sqlite3.connect(path) as conn:
            return [r[0] for r in conn.execute(
                "SELECT time_user_id FROM users WHERE active=1 "
                "AND time_user_id IS NOT NULL AND time_user_id<>'' ORDER BY id")]
    except Exception:
        logger.exception("active_time_ids failed")
        return []


def create_adapter():
    if settings.MESSENGER == "corporate":
        adapter_type = CorporateAdapter
        protocol = os.environ.get("CORP_PROTOCOL", "gateway")
        default_mode = "ws" if protocol == "time" else "poll"
        extra = {}
        if protocol == "bitrix_bot":
            from messenger.bitrix_adapter import BitrixAdapter
            adapter_type = BitrixAdapter
            extra = {"bot_id": int(os.environ.get("CORP_BOT_ID", "0")),
                     "bot_token": os.environ.get("CORP_BOT_TOKEN", ""),
                     "command": os.environ.get("CORP_COMMAND", "cu_action")}
        elif protocol == "time":
            from messenger.time_adapter import TimeAdapter
            adapter_type = TimeAdapter
            host = os.environ.get("CORP_LISTEN_HOST", "127.0.0.1")
            port = os.environ.get("CORP_LISTEN_PORT", "8081")
            extra = {
                "action_url": os.environ.get("TIME_ACTION_URL", f"http://{host}:{port}/time/action"),
                "bot_user_id": os.environ.get("TIME_BOT_USER_ID", ""),
            }
        elif protocol != "gateway":
            raise ValueError("CORP_PROTOCOL must be gateway, bitrix_bot, or time")
        return adapter_type(corp_url=settings.CORP_URL or os.environ.get("CORP_URL", ""),
                                corp_token=settings.CORP_TOKEN or os.environ.get("CORP_TOKEN", ""),
                                update_mode=os.environ.get("CORP_UPDATE_MODE", default_mode),
                                webhook_token=os.environ.get("CORP_WEBHOOK_TOKEN", ""), **extra)
    if settings.MESSENGER != "telegram":
        raise ValueError(f"Неизвестный MESSENGER: {settings.MESSENGER}")
    if not settings.BOT_TOKEN or settings.BOT_TOKEN == "0000000000:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA":
        raise ValueError("BOT_TOKEN не настроен: укажите токен в конфигурации Васко (services/settings.py)")
    return TelegramAdapter(settings.BOT_TOKEN)


def create_dispatcher(adapter, deps=None, student_ports=None, staff_ports=None):
    if deps:
        if student_ports is None:
            student_ports = deps.get("student_ports")
        if staff_ports is None:
            staff_ports = deps.get("staff_ports")
    dp = Dispatcher(storage=MemoryStorage())
    dp["adapter"] = adapter                            # ← workflow_data для ActionMiddleware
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


def _init_services(adapter, *, test_service=None):
    """Поднять БД, репозитории и сервисы. Возвращает deps для scheduler."""
    from db.database import Database, init_db, connection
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

    # 1) инициализация схемы + индексов (идемпотентно)
    init_db(config.DB_PATH)
    # 2) сид админов из ADMIN_SEED_IDS (идемпотентно)
    try:
        seed_admins(db_path=config.DB_PATH)
    except Exception:
        logger.exception("seed_admins failed")

    db = Database(config.DB_PATH)
    repo_users = RepoUsers(db)
    repo_slots = RepoSlots(db)
    repo_bookings = RepoBookings(db)
    repo_waitlist = RepoWaitlist(db)
    repo_logs = RepoLogs(db)
    repo_specialists = SpecialistRepository(db)

    UserService.init(db)
    BookingService.init(repo_slots, repo_bookings,
                        close_before_min=config.CLOSE_BEFORE_MIN)
    # notify сохраняем: иначе уведомления при close и офферах не уходят (P1, B6).
    SlotService.init(repo_slots, repo_bookings, repo_users=repo_users,
                     tz=config.TZ, notify=adapter.send_message)
    WaitlistService.init(repo_slots, repo_waitlist,
                         offer_timeout_min=config.OFFER_TIMEOUT_MIN,
                         repo_bookings=repo_bookings,
                         notify=adapter.send_message)

    from bot.port_bindings import ConnectedStaffPorts, ConnectedStudentPorts
    from db.repo_ui import UIRepository
    from pathlib import Path

    # Артефакты относятся к конкретной БД, а не к случайной рабочей директории.
    data_dir = Path(config.DB_PATH).resolve().parent
    conn_factory = lambda db_path=config.DB_PATH: connection(db_path)
    list_service = ListService(repo_users, repo_specialists, repo_logs, data_dir / "uploads",
                               conn_factory=conn_factory)
    report_service = ReportService(conn_factory=conn_factory, reports_dir=data_dir / "reports")
    admin_ports = StaffPorts(repo_users=repo_users, user_service=UserService)
    staff_ports = ConnectedStaffPorts(
        list_service, report_service,
        specialists=repo_specialists, slots=repo_slots, tz=config.TZ,
        admins_provider=admin_ports.list_admins,
    )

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
        "user_service": UserService,
        "booking_service": BookingService,
        "slot_service": SlotService,
        "waitlist_service": WaitlistService,
        "adapter": adapter,
        "settings": config,
        # ЗАГЛУШКА Кирилла: передать готовый TestService, когда он появится.
        "student_ports": ConnectedStudentPorts(UIRepository(db), repo_bookings, tz=config.TZ,
                                               test_service=test_service),
        "staff_ports": staff_ports,
    }


async def main() -> int:
    adapter = None
    dp = None
    deps = None
    try:
        adapter = create_adapter()
        if hasattr(adapter, "download_file"):
            adapter.poll_users_provider = _active_time_ids
        if isinstance(adapter, CorporateAdapter) and (not adapter.corp_url or not adapter.corp_token):
            raise ValueError("Corporate transport requires CORP_URL and CORP_TOKEN")
        deps = _init_services(adapter)
        dp = create_dispatcher(adapter, deps=deps, staff_ports=deps["staff_ports"])
        if isinstance(adapter, CorporateAdapter):
            from bot.corporate_runtime import run_corporate
            await run_corporate(dp, adapter)
        else:
            await dp.start_polling(adapter.bot, close_bot_session=False)
        return 0
    except ValueError as exc:
        logger.error("Ошибка конфигурации: %s", exc)
        return 1
    except Exception:
        logger.exception("Ошибка запуска бота")
        return 1
    finally:
        if dp:
            await dp.storage.close()
        if adapter is not None:
            await adapter.close()
        if deps:
            deps["database"].close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))