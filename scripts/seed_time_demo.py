"""Тестовый сид для корпоративного мессенджера Time.

Запуск (на сервере, после `set -a; . /etc/tgbot.env; set +a`):
    venv/bin/python -m scripts.seed_time_demo

Берёт Time-идентификаторы (26 символов) из окружения и создаёт пользователей
в БД бота. Внутренний messenger_id вычисляется той же функцией, что использует
TimeAdapter, поэтому бот узнаёт людей по их настоящим Time ID — вручную
пересчитывать ничего не нужно.

Переменные:
    DB_PATH                  путь к БД (обязательно)
    SEED_TIME_PSYCHOLOGIST   Time ID психолога (обязательно)
    SEED_TIME_STUDENT_1      Time ID студента 1 (обязательно)
    SEED_TIME_ADMIN          Time ID администратора (обязательно)
    SEED_TIME_STUDENT_2      Time ID студента 2 (необязательно)
    SEED_TIME_ADMIN_2        Time ID второго администратора (необязательно)
    SEED_TIME_DAYS           сколько дней слотов создать (по умолчанию 7)

Повторный запуск идемпотентен: пользователи обновляются, слоты не дублируются.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.database import get_connection, init_db
from messenger.time_adapter import time_user_id_to_int

# (переменная окружения, роль, имя по умолчанию, тип специалиста)
PEOPLE = [
    ("SEED_TIME_STUDENT_1", "student", "Студент 1", None),
    ("SEED_TIME_STUDENT_2", "student", "Студент 2", None),
    ("SEED_TIME_PSYCHOLOGIST", "specialist", "Психолог", "psychologist"),
    ("SEED_TIME_ADMIN", "admin", "Администратор 1", None),
    ("SEED_TIME_ADMIN_2", "admin", "Администратор 2", None),
]
REQUIRED = {"SEED_TIME_STUDENT_1", "SEED_TIME_PSYCHOLOGIST", "SEED_TIME_ADMIN"}

# Часы начала слотов в UTC. В Москве это 13, 15, 17, 19, 21.
SLOT_HOURS_UTC = (10, 12, 14, 16, 18)
DEFAULT_DAYS = 7


def _upsert_user(conn, messenger_id: int, role: str, full_name: str) -> tuple[int, bool]:
    mid = str(messenger_id)
    row = conn.execute("SELECT id FROM users WHERE messenger_id=?", (mid,)).fetchone()
    if row is not None:
        uid = int(row["id"])
        conn.execute(
            "UPDATE users SET role=?, full_name=?, active=1, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
            (role, full_name, uid),
        )
        return uid, False
    cur = conn.execute(
        "INSERT INTO users(messenger_id, role, full_name, active) VALUES(?,?,?,1)",
        (mid, role, full_name),
    )
    return int(cur.lastrowid), True


def _ensure_specialist(conn, user_id: int, specialist_type: str) -> int:
    row = conn.execute("SELECT id FROM specialists WHERE user_id=?", (user_id,)).fetchone()
    if row is not None:
        conn.execute("UPDATE specialists SET type=? WHERE id=?", (specialist_type, int(row["id"])))
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO specialists(user_id, type) VALUES(?,?)", (user_id, specialist_type)
    )
    return int(cur.lastrowid)


def _ensure_slots(conn, specialist_id: int, days: int) -> int:
    created = 0
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for offset in range(1, days + 1):
        day = base + timedelta(days=offset)
        for hour in SLOT_HOURS_UTC:
            start = day.replace(hour=hour)
            end = start + timedelta(hours=1)
            exists = conn.execute(
                "SELECT 1 FROM slots WHERE specialist_id=? AND start_at=?",
                (specialist_id, start.isoformat()),
            ).fetchone()
            if exists is not None:
                continue
            conn.execute(
                "INSERT INTO slots(specialist_id, start_at, end_at, status) "
                "VALUES(?,?,?,'free')",
                (specialist_id, start.isoformat(), end.isoformat()),
            )
            created += 1
    return created


def seed(db_path: str | None = None) -> dict:
    db = (db_path or os.environ.get("DB_PATH", "")).strip()
    if not db:
        raise SystemExit("[seed_time] не задан DB_PATH")

    raw_days = os.environ.get("SEED_TIME_DAYS", str(DEFAULT_DAYS)).strip()
    try:
        days = int(raw_days)
    except ValueError:
        raise SystemExit("[seed_time] SEED_TIME_DAYS должен быть целым числом")
    if days < 1:
        raise SystemExit("[seed_time] SEED_TIME_DAYS должен быть >= 1")

    init_db(db)
    stats = {"users": 0, "updated": 0, "specialists": 0, "slots": 0, "rows": []}

    conn = get_connection(db)
    try:
        for key, role, default_name, specialist_type in PEOPLE:
            raw = os.environ.get(key, "").strip()
            if not raw:
                if key in REQUIRED:
                    raise SystemExit(f"[seed_time] не задана обязательная переменная {key}")
                continue

            try:
                messenger_id = time_user_id_to_int(raw)
            except ValueError:
                raise SystemExit(f"[seed_time] некорректный Time ID в {key}: {raw!r}")

            full_name = os.environ.get(f"{key}_NAME", default_name).strip() or default_name
            user_id, created = _upsert_user(conn, messenger_id, role, full_name)
            stats["users" if created else "updated"] += 1

            specialist_id = None
            if role == "specialist":
                specialist_id = _ensure_specialist(conn, user_id, specialist_type or "psychologist")
                stats["specialists"] += 1
                conn.execute("DELETE FROM admins WHERE user_id=?", (user_id,))
            elif role == "admin":
                conn.execute("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (user_id,))
                conn.execute("DELETE FROM specialists WHERE user_id=?", (user_id,))
            else:
                conn.execute("DELETE FROM specialists WHERE user_id=?", (user_id,))
                conn.execute("DELETE FROM admins WHERE user_id=?", (user_id,))

            stats["rows"].append((full_name, role, raw, messenger_id, specialist_id))

            if specialist_id is not None:
                stats["slots"] += _ensure_slots(conn, specialist_id, days)
        conn.commit()
    finally:
        conn.close()

    return stats


def main() -> None:
    stats = seed()
    db = os.environ.get("DB_PATH", "")
    print(f"[seed_time] БД: {db}")
    print(f"{'имя':<20} {'роль':<11} {'Time ID':<27} {'messenger_id':<17} specialists.id")
    for full_name, role, raw, messenger_id, specialist_id in stats["rows"]:
        print(f"{full_name:<20} {role:<11} {raw:<27} {messenger_id:<17} {specialist_id or '-'}")
    print(
        f"[seed_time] создано пользователей: {stats['users']}, "
        f"обновлено: {stats['updated']}, слотов добавлено: {stats['slots']}"
    )


if __name__ == "__main__":
    main()