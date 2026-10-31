"""
Сервис работы с пользователями.
Ответственность: Васко.

TODO (Васко): заменить на реальные запросы к БД.
Интерфейс: UserService.get_by_messenger_id(messenger_id) -> Optional[dict]
"""

from __future__ import annotations

from typing import Any, Optional


class UserService:
    """Заглушка UserService (Васко)."""

    @staticmethod
    def get_by_messenger_id(messenger_id: int) -> Optional[dict[str, Any]]:
        """
        Получить пользователя по messenger_id.
        Возвращает dict с полями: id, messenger_id, role (student/specialist/admin), is_active.
        """
        # TODO (Васко): real DB query
        from .settings import ALLOWED_MESSENGER_IDS
        if messenger_id not in ALLOWED_MESSENGER_IDS:
            return None
        return {
            "id": messenger_id,
            "messenger_id": messenger_id,
            "role": "student",
            "is_active": True,
        }

    @staticmethod
    def get_role(messenger_id: int) -> Optional[str]:
        user = UserService.get_by_messenger_id(messenger_id)
        return user["role"] if user else None
