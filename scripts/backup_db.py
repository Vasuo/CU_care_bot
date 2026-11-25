"""Создание SQLite backup через online backup API и хранение последних N копий.

Запуск: python -m scripts.backup_db
Переменные: DB_PATH (источник), BACKUP_DIR (каталог), BACKUP_KEEP (число копий).
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup_database(db_path: str | Path | None = None,
                    backup_dir: str | Path | None = None,
                    keep: int | None = None) -> Path:
    source = Path(db_path or os.environ.get("DB_PATH", "data/bot.db"))
    destination_dir = Path(backup_dir or os.environ.get("BACKUP_DIR", "backups"))
    keep_count = int(keep if keep is not None else os.environ.get("BACKUP_KEEP", "7"))
    if keep_count < 1:
        raise ValueError("BACKUP_KEEP должен быть не меньше 1")
    if not source.exists():
        raise FileNotFoundError(f"База данных не найдена: {source}")
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    destination = destination_dir / f"bot_{stamp}.db"
    src = sqlite3.connect(str(source), timeout=30)
    dst = sqlite3.connect(str(destination))
    try:
        src.backup(dst)
        check = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise sqlite3.DatabaseError(f"integrity_check failed: {check}")
    except Exception:
        dst.close()
        src.close()
        destination.unlink(missing_ok=True)
        raise
    else:
        dst.close()
        src.close()
    backups = sorted(destination_dir.glob("bot_*.db"),
                     key=lambda item: (item.stat().st_mtime_ns, item.name),
                     reverse=True)
    for old in backups[keep_count:]:
        old.unlink(missing_ok=True)
    return destination


if __name__ == "__main__":
    result = backup_database()
    print(f"Backup created: {result}")
