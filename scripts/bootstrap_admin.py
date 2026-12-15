"""Первый администратор по логину Time.

    python -m scripts.bootstrap_admin v.kopaev "Василий Копаев" [роль]
"""
import json
import os
import sqlite3
import sys
import urllib.request
from pathlib import Path

from messenger.time_adapter import time_user_id_to_int

ENV = "/etc/tgbot.env"


def setting(name, default=""):
    if os.environ.get(name):
        return os.environ[name].strip()
    try:
        for line in open(ENV, encoding="utf-8"):
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def resolve(login, url, token):
    req = urllib.request.Request(
        f"{url.rstrip('/')}/api/v4/users/username/{login}",
        headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("id")
    except Exception as exc:
        print("ошибка запроса:", repr(exc))
        return None


def main(argv):
    if len(argv) < 2:
        print('использование: python -m scripts.bootstrap_admin <login> "<ФИО>" [роль]')
        return 2
    login = argv[1].strip().lstrip("@")
    full_name = argv[2] if len(argv) > 2 else login
    role = (argv[3] if len(argv) > 3 else "admin").strip()
    url, token = setting("CORP_URL"), setting("CORP_TOKEN")
    db_path = setting("DB_PATH", "/opt/project/data/time.db")
    if not url or not token:
        print("CORP_URL/CORP_TOKEN не заданы")
        return 1
    time_id = resolve(login, url, token)
    if not time_id:
        print("Time ID не получен")
        return 1
    messenger_id = str(time_user_id_to_int(str(time_id)))
    print("логин:", login, "| Time ID:", time_id, "| messenger_id:", messenger_id)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=ON")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
        conn.executescript((Path(__file__).resolve().parent.parent / "db" / "schema.sql").read_text(encoding="utf-8"))
        print("схема создана")

    row = conn.execute("SELECT id FROM users WHERE messenger_id=?", (messenger_id,)).fetchone()
    if row:
        uid = int(row[0])
        conn.execute("UPDATE users SET role=?, full_name=?, time_user_id=?, active=1, "
                     "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                     (role, full_name, time_id, uid))
        action = "обновлён"
    else:
        uid = int(conn.execute("INSERT INTO users(messenger_id, time_user_id, role, full_name, active) "
                               "VALUES (?,?,?,?,1)", (messenger_id, time_id, role, full_name)).lastrowid)
        action = "создан"

    if role == "admin":
        conn.execute("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (uid,))
        conn.execute("DELETE FROM specialists WHERE user_id=?", (uid,))
    elif role == "specialist":
        conn.execute("INSERT OR IGNORE INTO specialists(user_id, type) VALUES(?,'psychologist')", (uid,))
        conn.execute("DELETE FROM admins WHERE user_id=?", (uid,))
    conn.commit()
    print(f"пользователь {action}: id={uid}, роль={role}")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
