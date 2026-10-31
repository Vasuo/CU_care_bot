"""Конфигурация проекта.
Здесь хранятся все настройки: BOT_TOKEN, MESSENGER, LOG_LEVEL, DB.
Ответственность: Васко.

TODO (Васко): заменить заглушки на реальные значения из config.
"""

from enum import Enum

class MESSENGER_TYPE(str, Enum):
    TELEGRAM = "telegram"
    CORPORATE = "corporate"


# ================================
# Васко: конфиг
# ================================
# TODO (Васко): вынести в отдельный config / .env, заменить заглушки
BOT_TOKEN = "0000000000:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"  # заменить на реальный токен
MESSENGER = MESSENGER_TYPE.TELEGRAM  # telegram | corporate
LOG_LEVEL = "INFO"  # DEBUG | INFO | WARNING | ERROR

# Тест-пользователи / доступ (реализует Васко)
ALLOWED_MESSENGER_IDS = {123456789}  # test user id

# База данных (реализует Васко)
DATABASE_URL = "sqlite:///./cunitar.db"


def log_level_to_int(level: str) -> int:
    """Преобразовать строку уровня в константу logging."""
    mapping = {
        "DEBUG": 10,
        "INFO": 20,
        "WARNING": 30,
        "ERROR": 40,
    }
    return mapping.get(level.upper(), 20)
