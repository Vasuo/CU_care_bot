"""Демо-сид: 1 наставник, 1 психолог, 1 студент, слоты на 7 дней.

Запуск: python -m scripts.seed_demo
DB_PATH берётся из env (по умолчанию data/bot.db). BOT_TOKEN не требуется.
Идемпотентен: повторный запуск не дублирует пользователей/слоты.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.database import get_connection, init_db


SPECIALISTS = [
    # (messenger_id, full_name, type)
    ("900000001", "Демо Наставник", "mentor"),
    ("900000002", "Демо Психолог", "psychologist"),
]
STUDENT = ("900000100", "Демо Студент")

# 5 слотов на каждый из 7 дней, 60 минут
SLOT_HOURS_UTC = [10, 12, 14, 16, 18]


def _user_id(conn, messenger_id: str) -> int | None:
    row = conn.execute("SELECT id FROM users WHERE messenger_id=?", (messenger_id,)).fetchone()
    return int(row["id"]) if row else None


def seed_demo(db_path: str | None = None) -> dict:
    db = db_path or os.environ.get("DB_PATH", "data/bot.db")
    init_db(db)
    stats = {"specialists": 0, "slots": 0, "student": 0}
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    with get_connection(db) as conn:
        # специалисты
        for messenger_id, full_name, stype in SPECIALISTS:
            uid = _user_id(conn, messenger_id)
            if uid is None:
                cur = conn.execute(
                    "INSERT INTO users(messenger_id, role, full_name) VALUES(?, 'specialist', ?)",
                    (messenger_id, full_name),
                )
                uid = int(cur.lastrowid)
                stats["specialists"] += 1
            row = conn.execute("SELECT id FROM specialists WHERE user_id=?", (uid,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO specialists(user_id, type) VALUES(?, ?)", (uid, stype))
            spec_id = int(conn.execute(
                "SELECT id FROM specialists WHERE user_id=?", (uid,)
            ).fetchone()["id"])
            for day_offset in range(1, 8):
                for hour in SLOT_HOURS_UTC:
                    start = (now + timedelta(days=day_offset)).replace(hour=hour)
                    end = start + timedelta(hours=1)
                    exists = conn.execute(
                        "SELECT 1 FROM slots WHERE specialist_id=? AND start_at=?",
                        (spec_id, start.isoformat()),
                    ).fetchone()
                    if exists:
                        continue
                    conn.execute(
                        "INSERT INTO slots(specialist_id, start_at, end_at, status) "
                        "VALUES(?,?,?,'free')",
                        (spec_id, start.isoformat(), end.isoformat()),
                    )
                    stats["slots"] += 1
        # студент
        if _user_id(conn, STUDENT[0]) is None:
            conn.execute(
                "INSERT INTO users(messenger_id, role, full_name) VALUES(?, 'student', ?)",
                STUDENT,
            )
            stats["student"] = 1
        conn.commit()
    return stats


if __name__ == "__main__":
    print(seed_demo())