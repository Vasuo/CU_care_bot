"""Работа со слотами специалистов."""
from __future__ import annotations

import sqlite3
from typing import Any

from db.database import get_connection


class RepoSlots:
    """Репозиторий слотов. Принимает Database (main) или db_path (Иван)."""

    def __init__(self, db: Any):
        self.db_path: str | None = getattr(db, "db_path", db) if not isinstance(db, sqlite3.Connection) else None

    def create(self, *args: Any, **kw: Any) -> int:
        if args:
            names = ("specialist_id", "start_at", "end_at", "created_by", "status")
            if len(args) > len(names):
                raise TypeError("Слишком много позиционных аргументов")
            kw = {**dict(zip(names, args)), **kw}
        required = ("specialist_id", "start_at", "end_at")
        missing = [n for n in required if n not in kw]
        if missing:
            raise ValueError(f"Не хватает полей: {', '.join(missing)}")
        allowed = {"specialist_id", "start_at", "end_at", "created_by", "status"}
        unknown = set(kw) - allowed
        if unknown:
            raise ValueError(f"Неизвестные поля: {', '.join(sorted(unknown))}")
        kw.setdefault("status", "free")
        columns = list(kw)
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                f"INSERT INTO slots ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                [kw[k] for k in columns],
            )
            return int(cur.lastrowid)

    def try_book(self, slot_id: int) -> bool:
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE slots SET status='booked', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id=? AND status='free'", (slot_id,))
            return cur.rowcount == 1

    def release(self, slot_id: int) -> bool:
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE slots SET status='free', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id=? AND status='booked'", (slot_id,))
            return cur.rowcount == 1

    def list_free(self, *args: Any, **filters: Any) -> list[dict]:
        limit, offset = 10, 0
        if args:
            if isinstance(args[0], dict):
                filters = {**args[0], **filters}
                if len(args) > 1:
                    limit = args[1]
                if len(args) > 2:
                    offset = args[2]
            else:
                raise TypeError("Ожидался словарь фильтров")
        limit = filters.pop("limit", limit)
        offset = filters.pop("offset", offset)
        aliases = {"start_from": "from_at", "start_to": "to_at"}
        for old, new in aliases.items():
            if old in filters and new not in filters:
                filters[new] = filters.pop(old)
        allowed = {"specialist_type", "specialist_id", "from_at", "to_at"}
        unknown = set(filters) - allowed
        if unknown:
            raise ValueError(f"Неизвестные фильтры: {', '.join(sorted(unknown))}")
        if limit < 1 or offset < 0:
            raise ValueError("limit должен быть > 0, offset >= 0")
        # JOIN users, чтобы отдать имя специалиста для UI Вовы
        sql = (
            "SELECT s.*, "
            "       u.full_name AS specialist, "
            "       sp.type AS specialist_type "
            "FROM slots s "
            "JOIN specialists sp ON sp.id = s.specialist_id "
            "JOIN users u ON u.id = sp.user_id "
            "WHERE s.status='free'"
        )
        params: list[Any] = []
        for key, clause in (
            ("specialist_type", "sp.type = ?"),
            ("specialist_id", "s.specialist_id = ?"),
            ("from_at", "s.start_at >= ?"),
            ("to_at", "s.start_at <= ?"),
        ):
            if key in filters:
                sql += " AND " + clause
                params.append(filters[key])
        sql += " ORDER BY s.start_at LIMIT ? OFFSET ?"
        params.extend((limit, offset))
        with get_connection(self.db_path) as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def close(self, slot_id: int) -> bool:
        # Закрываем и свободный, и занятый (SlotService.close сначала отменяет брони)
        with get_connection(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE slots SET status='closed', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id=? AND status IN ('free','booked')", (slot_id,))
            return cur.rowcount == 1

    def get(self, slot_id: int) -> dict | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone()
            return dict(row) if row is not None else None

    get_by_id = get


SlotRepository = RepoSlots