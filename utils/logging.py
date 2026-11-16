"""
Логирование бота.
Уровень логирования берётся из settings.LOG_LEVEL (Васко).

Здесь настраивается форматирование и вывод логов в консоль.
Возможна настройка файловых логов позже (неделя 2+).
"""

import logging

from services.settings import LOG_LEVEL, log_level_to_int

# Глобальный логгер проекта
logger = logging.getLogger("cunitar")


def setup_logging(name: str | None = None) -> logging.Logger:
    """Инициализировать логгер проекта согласно settings."""
    level = log_level_to_int(LOG_LEVEL)
    logger.setLevel(level)

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(level)
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logging.getLogger(name or "cunitar")


def get_logger(name: str | None = None) -> logging.Logger:
    """Получить логгер (создать/настроить при первом вызове)."""
    return setup_logging(name)


def mask_details(details: dict | None) -> dict:
    """Вернуть копию details с маскированием персональных данных."""
    result = dict(details or {})
    for key, value in list(result.items()):
        if value is None:
            continue
        normalized = str(key).lower()
        if normalized == "full_name":
            text = str(value).strip()
            result[key] = text[:1] + "***" if text else ""
        elif normalized == "messenger_id":
            text = str(value)
            result[key] = "***" + text[-4:] if text else "***"
        elif normalized == "comment":
            result[key] = "***"
    return result
