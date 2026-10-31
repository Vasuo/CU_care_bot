"""
Сервис планировщика / уведомлений (scheduler).
Ответственность: Кирилл.

TODO (Кирилл): реализовать хук запуска после старта бота.
Пока заглушка — основной бот стартует без зависимости от scheduler.
"""

from __future__ import annotations

from typing import Any, Optional


class Scheduler:
    """Заглушка Scheduler (Кирилл).

    TODO (Кирилл):
    - периодические уведомления (продвижение в очереди, напоминания о встречах)
    - хук запуска после старта бота (main.py хук)
    """

    def __init__(self, bot_token: str):
        self.bot_token = bot_token
        self._running = False
        self._task: Optional[Any] = None

    async def start(self) -> None:
        """Запустить планировщик. Хук из main.py."""
        self._running = True
        # TODO (Кирилл): real periodic task loop
        return None

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            # TODO (Кирилл): cancel
            self._task = None

    def is_running(self) -> bool:
        return self._running


def create_scheduler(bot_token: str) -> Scheduler:
    """Фабрика scheduler."""
    return Scheduler(bot_token)
