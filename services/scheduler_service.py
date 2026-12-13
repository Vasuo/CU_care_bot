"""Scheduler. Ответственность: Кирилл.

5 задач (паспорт, §7; волна 1):
  1. remind_day_before  — раз в час, окно [now+23h, now+24h], reminded_at IS NULL
  2. expire_unconfirmed — sweep каждые 5 мин, deadline = now + CONFIRM_WINDOW_MIN
  3. offer_timeout      — sweep каждые 5 мин, offered_at < now - OFFER_TIMEOUT_MIN
  4. close_before_hour  — sweep каждые 5 мин, слоты со start_at <= now + CLOSE_BEFORE_MIN
  5. cleanup_offers     — ежедневно, удаляет expired-записи старше 30 дней

Тексты уведомлений живут здесь (в scheduler), сервисы возвращают только коды.
Идемпотентность: reminded_at/условные UPDATE по статусу — повторный sweep
не дублирует действия.

Без APScheduler: чистый asyncio-цикл + интервалы. Совместимо с bot/main.py:
    scheduler = create_scheduler(settings.BOT_TOKEN)
    dp.startup.register(scheduler.start)
    dp.shutdown.register(scheduler.stop)
"""
from __future__ import annotations

import asyncio
import functools
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

from services.results import Codes

logger = logging.getLogger("cunitar.scheduler")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _setting(deps: dict, name: str, default: int) -> int:
    value = getattr(deps.get("settings"), name, None)
    return int(value) if value is not None else default


def _fmt_start(value, tz_name: str) -> str:
    """start_at -> 'ДД.ММ ЧЧ:ММ' в часовом поясе из settings; при ошибке — как есть."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        try:
            from zoneinfo import ZoneInfo
            moment = moment.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
        return moment.strftime("%d.%m %H:%M")
    except Exception:
        return str(value)


def _messenger_id(deps: dict, row_or_id) -> int | None:
    """Внутренний users.id -> messenger_id (Telegram ID) для adapter.send_message."""
    raw = row_or_id.get("messenger_id") if isinstance(row_or_id, dict) else None
    if raw in (None, ""):
        student_id = row_or_id.get("student_id") if isinstance(row_or_id, dict) else row_or_id
        user = deps.get("repo_users") and deps["repo_users"].get_by_id(int(student_id))
        raw = user.get("messenger_id") if user else None
    try:
        return int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


async def _notify_student(deps: dict, student, text: str) -> bool:
    """Доставка студенту; sender — adapter.send_message(messenger_id, text)."""
    mid = _messenger_id(deps, student)
    if mid is None:
        return False
    adapter = deps.get("adapter")
    if adapter is None:
        return False
    try:
        return bool(await adapter.send_message(mid, text))
    except Exception:
        logger.exception("send_message failed: user=%s", mid)
        return False


def _close_notify(deps: dict):
    """notify-callback для SlotService.close: он передаёт внутренний student_id."""
    async def notify(student_id: int, text: str) -> bool:
        return await _notify_student(deps, int(student_id), text)
    return notify


# ---------------- задачи ----------------

async def remind_day_before(deps: dict) -> None:
    """Раз в час: напоминание о слоте в окне [now+23h, now+24h].

    Idempotent: reminded_at IS NULL в выборке + простановка времени после
    успешной доставки. Повторный sweep ту же бронь не находит.
    """
    now = _utcnow()
    rows = deps["repo_bookings"].list_for_reminder(
        (now + timedelta(hours=23)).isoformat(), (now + timedelta(hours=24)).isoformat())
    sent = 0
    for row in rows:
        tz_name = getattr(deps.get("settings"), "TZ", "Europe/Moscow") or "Europe/Moscow"
        text = (f"Напоминание: завтра, {_fmt_start(row['start_at'], tz_name)}, "
                f"консультация у {row['specialist_name']}.")
        if await _notify_student(deps, row, text):
            result = deps["booking_service"].mark_reminded(int(row["booking_id"]))
            if result.code == Codes.OK:
                sent += 1
    logger.info("remind_day_before: sent=%d", sent)


async def expire_unconfirmed(deps: dict) -> None:
    """Sweep 5 мин: booked-брони со слотом до now + CONFIRM_WINDOW_MIN -> cancelled."""
    now = _utcnow()
    window = _setting(deps, "CONFIRM_WINDOW_MIN", 120)
    touched = deps["booking_service"].expire_unconfirmed(now + timedelta(minutes=window))
    for student_id in touched:
        await _notify_student(deps, int(student_id), "Запись отменена: не подтверждена вовремя.")
    logger.info("expire_unconfirmed: cancelled=%d", len(touched))


async def offer_timeout(deps: dict) -> None:
    """Sweep 5 мин: истёкшие офферы -> expired, следующий в очереди получает оффер.

    Idempotent: expire меняет статус условно, повторный sweep запись не находит.
    """
    now = _utcnow()
    timeout = _setting(deps, "OFFER_TIMEOUT_MIN", 30)
    rows = deps["repo_waitlist"].list_expired_offers(
        (now - timedelta(minutes=timeout)).isoformat())
    expired = offered = 0
    for row in rows:
        result = deps["waitlist_service"].expire(int(row["id"]))
        if result.code != Codes.OK:
            continue  # уже истёк/изменился — идемпотентность
        expired += 1
        await _notify_student(deps, row, "Предложение слота истекло.")
        nxt = deps["waitlist_service"].offer_next(int(row["slot_id"]))
        if nxt.code == Codes.OK and nxt.data.get("student_id") is not None:
            if await _notify_student(deps, int(nxt.data["student_id"]),
                                     "Освободилось место: вам отправлено предложение. Подтвердите запись в «Очереди»."):
                offered += 1
    logger.info("offer_timeout: expired=%d, offered=%d", expired, offered)


async def close_before_hour(deps: dict) -> None:
    """Sweep 5 мин: слоты со start_at <= now + CLOSE_BEFORE_MIN закрываются.

    РИСК (run_at_startup=True): после рестарта закроются все слоты в ближайший
    час — количество закрытых за запуск логируются для обсуждения с заказчиком.
    """
    now = _utcnow()
    close_min = _setting(deps, "CLOSE_BEFORE_MIN", 60)
    rows = deps["repo_slots"].list_starting_before((now + timedelta(minutes=close_min)).isoformat())
    closed = 0
    for row in rows:
        result = await deps["slot_service"].close(int(row["id"]), notify=_close_notify(deps))
        if result.code == Codes.OK:
            closed += 1
    logger.info("close_before_hour: closed=%d of %d", closed, len(rows))


async def cleanup_offers(deps: dict) -> None:
    """Раз в сутки: удаляет expired-записи очереди старше 30 дней (страховка)."""
    cutoff = (_utcnow() - timedelta(days=30)).isoformat()
    removed = deps["repo_waitlist"].delete_expired_before(cutoff)
    logger.info("cleanup_offers: removed=%d", removed)


@dataclass
class Task:
    name: str
    interval_sec: float
    fn: Callable[[], Awaitable[None]]
    run_at_startup: bool = False
    next_run: Optional[datetime] = field(default=None)


class Scheduler:
    def __init__(self, bot_token: str, *, now: Callable[[], datetime] = _utcnow):
        self.bot_token = bot_token
        self._now = now
        self._tasks: list[Task] = []
        self._loop_task: Optional[asyncio.Task] = None
        self._stopping = asyncio.Event()

    # ---------------- регистрация ----------------

    def register(self, name: str, interval_sec: float,
                 fn: Callable[[], Awaitable[None]],
                 run_at_startup: bool = False) -> None:
        self._tasks.append(Task(name=name, interval_sec=interval_sec,
                                fn=fn, run_at_startup=run_at_startup))

    def register_defaults(self, deps: dict) -> None:
        """Реальные задачи волны 1. deps из bot.main._init_services:

        {"database", "repo_users", "repo_slots", "repo_bookings", "repo_waitlist",
         "repo_logs", "repo_specialists", "adapter", "settings",
         "booking_service", "slot_service", "waitlist_service", ...}
        """
        self.register("remind_day_before", 3600,
                      functools.partial(remind_day_before, deps), run_at_startup=False)
        # Подтверждение записи не является обязательным (решение по продукту):
        # автоотмена неподтверждённых броней включается только явно.
        import os as _os
        if _os.environ.get("CONFIRM_REQUIRED", "1") != "0":
            self.register("expire_unconfirmed", 5 * 60,
                          functools.partial(expire_unconfirmed, deps), run_at_startup=True)
        self.register("offer_timeout", 5 * 60,
                      functools.partial(offer_timeout, deps), run_at_startup=True)
        self.register("close_before_hour", 5 * 60,
                      functools.partial(close_before_hour, deps), run_at_startup=True)
        self.register("cleanup_offers", 24 * 3600,
                      functools.partial(cleanup_offers, deps), run_at_startup=False)

    # ---------------- жизненный цикл ----------------

    async def start(self) -> None:
        if self._loop_task is not None and not self._loop_task.done():
            return
        self._stopping.clear()
        self._loop_task = asyncio.create_task(self._run(), name="cunitar.scheduler")
        logger.info("scheduler started (tasks=%d)", len(self._tasks))

    async def stop(self) -> None:
        self._stopping.set()
        if self._loop_task is not None:
            try:
                await asyncio.wait_for(self._loop_task, timeout=5)
            except asyncio.TimeoutError:
                self._loop_task.cancel()
            self._loop_task = None
        logger.info("scheduler stopped")

    def is_running(self) -> bool:
        return self._loop_task is not None and not self._loop_task.done()

    # ---------------- цикл ----------------

    async def _run(self) -> None:
        # начальный прогон задач с run_at_startup
        for task in self._tasks:
            if task.run_at_startup:
                task.next_run = self._now()

        while not self._stopping.is_set():
            now = self._now()
            soonest: Optional[datetime] = None
            for task in self._tasks:
                if task.next_run is None or task.next_run <= now:
                    await self._safe_run(task)
                    task.next_run = now + _td(task.interval_sec)
                if soonest is None or task.next_run < soonest:
                    soonest = task.next_run

            if soonest is None:
                timeout = 60.0
            else:
                timeout = max(0.1, (soonest - self._now()).total_seconds())
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=timeout)
                return  # пришёл stop()
            except asyncio.TimeoutError:
                continue

    async def _safe_run(self, task: Task) -> None:
        try:
            await task.fn()
        except Exception:
            logger.exception("scheduler task failed: %s", task.name)


def _td(seconds: float):
    from datetime import timedelta
    return timedelta(seconds=seconds)


def create_scheduler(bot_token: str, *, deps: dict | None = None) -> Scheduler:
    s = Scheduler(bot_token)
    if deps is not None:
        s.register_defaults(deps)
    return s