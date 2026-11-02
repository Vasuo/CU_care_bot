"""UserService поверх RepoUsers. Ответственность: Васко.

Сигнатура get_by_messenger_id — НЕ меняется (тесты Вовы патчат её).
"""
from __future__ import annotations

from typing import Any

from db.database import Database
from db.repo_users import RepoUsers
from services.settings import settings


class UserService:
    _db: Database | None = None
    _repo: RepoUsers | None = None

    @classmethod
    def init(cls, db: Database) -> None:
        cls._db = db
        cls._repo = RepoUsers(db)

    @classmethod
    def _ensure(cls) -> RepoUsers:
        if cls._repo is None:
            cls.init(Database(settings.DB_PATH))
        return cls._repo  # type: ignore[return-value]

    @classmethod
    def get_by_messenger_id(cls, messenger_id: int) -> dict[str, Any] | None:
        return cls._ensure().get_by_messenger_id(messenger_id)

    @classmethod
    def get_by_id(cls, user_id: int) -> dict[str, Any] | None:
        return cls._ensure().get(user_id)

    @classmethod
    def get_role(cls, messenger_id: int) -> str | None:
        user = cls.get_by_messenger_id(messenger_id)
        return user["role"] if user else None

    @classmethod
    def is_active(cls, user_id: int) -> bool:
        return cls._ensure().is_active(user_id)