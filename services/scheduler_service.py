"""Scheduler. Ответственность: Кирилл.

5 задач (паспорт, §7):
  1. remind_day_before  — cron 10:00 (по reminded_at)
  2. expire_unconfirmed — sweep каждые 5 мин (по статусу)
  3. offer_timeout      — sweep каждые 5 мин (по offered_at)
  4. close_before_hour  — sweep каждые 5 мин (по статусу слота)
  5. cleanup_offers     — ежедневно

Без APScheduler: чистый asyncio-цикл + интервалы. Совместимо с bot/main.py:
    scheduler = create_scheduler(settings.BOT_TOKEN)
    dp.startup.register(scheduler.start)
    dp.shutdown.register(scheduler.stop)
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

logger = logging.getLogger("cunitar.scheduler")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
        """Кирилл: здесь навесить реальные функции с репозиториями из deps.

        deps: {"booking_service": BookingService, "slot_service": SlotService,
               "waitlist_service": WaitlistService, "repo_*": ...}
        """
        # Заглушки: логируют факт срабатывания, чтобы цикл был наблюдаемым.
        async def _remind():
            logger.info("remind_day_before: tick")

        async def _expire_unconfirmed():
            logger.info("expire_unconfirmed: tick")

        async def _offer_timeout():
            logger.info("offer_timeout: tick")

        async def _close_before_hour():
            logger.info("close_before_hour: tick")

        async def _cleanup_offers():
            logger.info("cleanup_offers: tick")

        self.register("remind_day_before", 24 * 3600, _remind, run_at_startup=False)
        self.register("expire_unconfirmed", 5 * 60, _expire_unconfirmed, run_at_startup=True)
        self.register("offer_timeout", 5 * 60, _offer_timeout, run_at_startup=True)
        self.register("close_before_hour", 5 * 60, _close_before_hour, run_at_startup=True)
        self.register("cleanup_offers", 24 * 3600, _cleanup_offers, run_at_startup=False)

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