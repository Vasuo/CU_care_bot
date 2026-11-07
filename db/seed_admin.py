"""Идемпотентно создаёт админов из settings.ADMIN_SEED_IDS."""
from __future__ import annotations

from db.database import get_connection, init_db, transaction


def _seed_ids(admin_seed_ids=None) -> list[int]:
    if admin_seed_ids is not None:
        return [int(x) for x in admin_seed_ids]
    try:
        from services.settings import settings
        return [int(x) for x in settings.ADMIN_SEED_IDS]
    except Exception:
        return []


def seed_admins(admin_seed_ids=None, db_path: str | None = None) -> int:
    ids = _seed_ids(admin_seed_ids)
    if not ids:
        return 0
    created = 0
    with get_connection(db_path) as conn:
        with transaction(conn):
            for messenger_id in ids:
                mid = str(messenger_id)
                row = conn.execute("SELECT id FROM users WHERE messenger_id=?", (mid,)).fetchone()
                if row:
                    user_id = int(row["id"])
                    conn.execute(
                        "UPDATE users SET role='admin', active=1, "
                        "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                        (user_id,),
                    )
                else:
                    cur = conn.execute(
                        "INSERT INTO users(messenger_id, role, full_name) "
                        "VALUES (?, 'admin', ?)",
                        (mid, f"Администратор {mid}"),
                    )
                    user_id = int(cur.lastrowid)
                    created += 1
                conn.execute("INSERT OR IGNORE INTO admins(user_id) VALUES (?)", (user_id,))
    return created


if __name__ == "__main__":
    init_db()
    print(f"Создано администраторов: {seed_admins()}")