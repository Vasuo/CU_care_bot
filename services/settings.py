"""Конфигурация проекта. Читается из env. Ответственность: Васко."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from enum import Enum


class MESSENGER_TYPE(str, Enum):
    TELEGRAM = "telegram"
    CORPORATE = "corporate"


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"[config] Не задана обязательная переменная {name}", file=sys.stderr)
        raise SystemExit(1)
    return value


def _parse_int_list(name: str) -> list[int]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return []
    try:
        return [int(x.strip()) for x in raw.split(",") if x.strip()]
    except ValueError:
        print(f"[config] {name} должен быть списком int через запятую", file=sys.stderr)
        raise SystemExit(1)


def _parse_int(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default)).strip()
    try:
        return int(raw)
    except ValueError:
        print(f"[config] {name} должен быть int", file=sys.stderr)
        raise SystemExit(1)


@dataclass(frozen=True)
class Settings:
    BOT_TOKEN: str
    DB_PATH: str
    TZ: str
    ADMIN_SEED_IDS: list[int]
    OFFER_TIMEOUT_MIN: int
    REMIND_HOUR: int
    CLOSE_BEFORE_MIN: int
    CONFIRM_WINDOW_MIN: int
    LOG_LEVEL: str
    MESSENGER: MESSENGER_TYPE
    CORP_URL: str = ""
    CORP_TOKEN: str = ""

    @property
    def DATABASE_URL(self) -> str:
        return f"sqlite:///{self.DB_PATH}"


def _build() -> Settings:
    messenger_raw = os.environ.get("MESSENGER", "telegram").strip().lower()
    try:
        messenger = MESSENGER_TYPE(messenger_raw)
    except ValueError:
        print(f"[config] MESSENGER={messenger_raw!r} не поддерживается", file=sys.stderr)
        raise SystemExit(1)

    return Settings(
        BOT_TOKEN=_require("BOT_TOKEN") if messenger == MESSENGER_TYPE.TELEGRAM else os.environ.get("BOT_TOKEN", "corporate-local"),
        DB_PATH=_require("DB_PATH"),
        TZ=os.environ.get("TZ", "Europe/Moscow").strip(),
        ADMIN_SEED_IDS=_parse_int_list("ADMIN_SEED_IDS"),
        OFFER_TIMEOUT_MIN=_parse_int("OFFER_TIMEOUT_MIN", 30),
        REMIND_HOUR=_parse_int("REMIND_HOUR", 10),
        CLOSE_BEFORE_MIN=_parse_int("CLOSE_BEFORE_MIN", 60),
        CONFIRM_WINDOW_MIN=_parse_int("CONFIRM_WINDOW_MIN", 120),
        LOG_LEVEL=os.environ.get("LOG_LEVEL", "INFO").upper(),
        MESSENGER=messenger,
        CORP_URL=os.environ.get("CORP_URL", "").strip(),
        CORP_TOKEN=os.environ.get("CORP_TOKEN", "").strip(),
    )


settings = _build()

# Совместимость со старыми импортами (bot/main.py, utils/logging.py, services/__init__.py)
BOT_TOKEN = settings.BOT_TOKEN
DB_PATH = settings.DB_PATH
TZ = settings.TZ
ADMIN_SEED_IDS = settings.ADMIN_SEED_IDS
OFFER_TIMEOUT_MIN = settings.OFFER_TIMEOUT_MIN
REMIND_HOUR = settings.REMIND_HOUR
CLOSE_BEFORE_MIN = settings.CLOSE_BEFORE_MIN
CONFIRM_WINDOW_MIN = settings.CONFIRM_WINDOW_MIN
LOG_LEVEL = settings.LOG_LEVEL
MESSENGER = settings.MESSENGER
DATABASE_URL = settings.DATABASE_URL
CORP_URL = settings.CORP_URL
CORP_TOKEN = settings.CORP_TOKEN

def log_level_to_int(level: str) -> int:
    mapping = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}
    return mapping.get(level.upper(), 20)
