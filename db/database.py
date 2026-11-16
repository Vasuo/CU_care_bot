"""Тонкая обёртка над sqlite3 + функции совместимости.

API (Васко):
    db = Database(db_path)
    db.execute(sql, params=())      -> None
    db.fetchone(sql, params=())     -> dict | None
    db.fetchall(sql, params=())     -> list[dict]
    db.executemany(sql, rows)       -> None

Функции для совместимости с репозиториями Ивана:
    get_connection(db_path=None)    -> sqlite3.Connection
    transaction(conn=None)          -> contextmanager
    init_db(db_path=None)           -> None  (выполняет db/schema.sql)
"""
from __future__ import annotations

import contextlib
import itertools
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

_SAVEPOINT_IDS = itertools.count(1)


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")

    # --- API ---

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        self._conn.execute(sql, params)

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        self._conn.executemany(sql, rows)

    def executescript(self, script: str) -> None:
        self._conn.executescript(script)

    def close(self) -> None:
        self._conn.close()

    # --- context manager для транзакций ---

    def __enter__(self) -> "Database":
        self._conn.execute("BEGIN")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self._conn.execute("COMMIT")
        else:
            self._conn.execute("ROLLBACK")


# ---------- Совместимость с репозиториями Ивана ----------

def _resolve_db_path(db_path: str | Path | None = None) -> str:
    if db_path is None:
        # берём путь из services.settings, если он есть
        try:
            from services.settings import settings  # локальный импорт, чтобы не тянуть при импорте модуля
            db_path = settings.DB_PATH
        except Exception:
            db_path = "data/bot.sqlite3"
    return str(db_path)


def get_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = _resolve_db_path(db_path)
    if path != ":memory:":
        Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection | None = None) -> Iterator[sqlite3.Connection]:
    own_connection = conn is None
    connection = conn or get_connection()
    nested = connection.in_transaction
    savepoint = f"sp_{next(_SAVEPOINT_IDS)}"
    try:
        if nested:
            connection.execute(f"SAVEPOINT {savepoint}")
        else:
            connection.execute("BEGIN")
        yield connection
        if nested:
            connection.execute(f"RELEASE SAVEPOINT {savepoint}")
        else:
            connection.commit()
    except Exception:
        if nested:
            connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            connection.execute(f"RELEASE SAVEPOINT {savepoint}")
        else:
            connection.rollback()
        raise
    finally:
        if own_connection:
            connection.close()


def init_db(db_path: str | Path | None = None) -> None:
    base = Path(__file__).resolve().parent
    schema = (base / "schema.sql").read_text(encoding="utf-8")
    conn = get_connection(db_path)
    try:
        conn.executescript(schema)
        conn.commit()
    finally:
        conn.close()

# ---------- Контекстный менеджер с гарантированным close ----------

@contextlib.contextmanager
def connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Открывает соединение, коммитит при успехе, закрывает в любом случае.

    Использовать в репозиториях вместо `with get_connection(...) as conn`,
    потому что `with sqlite3.Connection` делает commit/rollback, но НЕ закрывает.
    """
    conn = get_connection(db_path)
    try:
        conn.execute("BEGIN") 
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()