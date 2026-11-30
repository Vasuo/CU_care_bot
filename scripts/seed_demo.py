"""Демо-сид под реальные ID команды: 2 студента, 1 психолог, 2 админа.

Запуск: python -m scripts.seed_demo
DB_PATH из env (по умолчанию data/bot.db). Идемпотентен.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.database import get_connection, init_db

# (messenger_id, full_name, role, specialist_type)
PEOPLE = [
    ("5232862031", "Студент 1", "student", None),
    ("5038121470", "Студент 2", "student", None),
    ("824619618",  "Психолог",  "specialist", "psychologist"),
    ("1196653020", "Админ 1",   "admin", None),
    ("5717889763", "Админ 2",   "admin", None),
]

SLOT_HOURS_UTC = [10, 12, 14, 16, 18]
DAYS = 7


def _user_id(conn, messenger_id):
    row = conn.execute("SELECT id FROM users WHERE messenger_id=?", (messenger_id,)).fetchone()
    return int(row["id"]) if row else None


def seed_demo(db_path: str | None = None) -> dict:
    db = db_path or os.environ.get("DB_PATH", "data/bot.db")
    init_db(db)
    stats = {"users": 0, "specialists": 0, "slots": 0}
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    with get_connection(db) as conn:
        for messenger_id, full_name, role, stype in PEOPLE:
            uid = _user_id(conn, messenger_id)
            if uid is None:
                cur = conn.execute(
                    "INSERT INTO users(messenger_id, role, full_name, active) "
                    "VALUES(?,?,?,1)",
                    (messenger_id, role, full_name),
                )
                uid = int(cur.lastrowid)
                stats["users"] += 1
            else:
                conn.execute(
                    "UPDATE users SET role=?, full_name=?, active=1 WHERE id=?",
                    (role, full_name, uid),
                )

            if role == "specialist":
                row = conn.execute("SELECT id FROM specialists WHERE user_id=?", (uid,)).fetchone()
                if row is None:
                    conn.execute("INSERT INTO specialists(user_id, type) VALUES(?,?)", (uid, stype))
                    stats["specialists"] += 1
                spec_id = int(conn.execute(
                    "SELECT id FROM specialists WHERE user_id=?", (uid,)
                ).fetchone()["id"])
                for day_offset in range(1, DAYS + 1):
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
            elif role == "admin":
                conn.execute("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (uid,))
            else:
                conn.execute("DELETE FROM specialists WHERE user_id=?", (uid,))
                conn.execute("DELETE FROM admins WHERE user_id=?", (uid,))

        conn.commit()
    return stats


if __name__ == "__main__":
    print(seed_demo())