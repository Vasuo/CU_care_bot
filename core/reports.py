"""Read-only отчёты по посещаемости, слотам, очереди и отменам.

ReportService не изменяет БД. Каждый метод возвращает ReportResult:
строки отчёта, краткую сводку и путь к CSV-файлу.
"""
from __future__ import annotations

import csv
import json
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable


@dataclass(frozen=True)
class ReportResult:
    report_type: str
    rows: list[dict[str, Any]]
    summary: str
    csv_path: Path | None = None

    @property
    def count(self) -> int:
        return len(self.rows)


class ReportService:
    """Генерация CSV-отчётов и текстовых сводок.

    Даты передаются как YYYY-MM-DD; обе границы периода включительны.
    Для queue_length текущие таблицы позволяют восстановить только состояние
    очереди на момент построения отчёта, но не исторические пики/средние.
    Для cancellations инициатор и причина читаются из action_log.
    """

    REPORT_COLUMNS = {
        "attendance": (
            "date", "specialist", "type", "booked", "attended",
            "no_show", "no_show_rate",
        ),
        "slot_load": (
            "specialist", "period", "total_slots", "occupied",
            "free", "load_percent",
        ),
        "queue_length": (
            "slot_or_segment", "date", "max_length", "average_length",
            "refusals",
        ),
        "cancellations": (
            "period", "cancelled_by", "count", "reason",
        ),
    }

    def __init__(self, conn_factory: Callable[[], AbstractContextManager] | None = None,
                 reports_dir: str | Path = "reports"):
        self.conn_factory = conn_factory
        self.reports_dir = Path(reports_dir)

    @staticmethod
    def _period(start_date: str | date, end_date: str | date) -> tuple[str, str]:
        start = start_date.isoformat() if isinstance(start_date, date) else str(start_date)
        end = end_date.isoformat() if isinstance(end_date, date) else str(end_date)
        try:
            start = date.fromisoformat(start[:10]).isoformat()
            end = date.fromisoformat(end[:10]).isoformat()
        except ValueError as exc:
            raise ValueError("Даты периода должны быть в формате YYYY-MM-DD") from exc
        if start > end:
            raise ValueError("Начало периода не может быть позже конца")
        return start, end

    def _build(self, report_type: str, rows: Iterable[dict], summary: str,
               export: bool = True) -> ReportResult:
        materialized = [dict(row) for row in rows]
        csv_path = self._write_csv(report_type, materialized) if export else None
        return ReportResult(report_type, materialized, summary, csv_path)

    def _write_csv(self, report_type: str, rows: list[dict]) -> Path:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.reports_dir / f"{report_type}_{stamp}.csv"
        columns = self.REPORT_COLUMNS[report_type]
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        return path

    @staticmethod
    def _number(value: Any) -> str:
        if isinstance(value, float):
            return f"{value:.1f}"
        return str(value)

    def attendance(self, start_date: str | date, end_date: str | date,
                   export: bool = True) -> ReportResult:
        """Посещаемость по дате слота, специалисту и типу специалиста."""
        start, end = self._period(start_date, end_date)
        sql = """
            SELECT substr(s.start_at, 1, 10) AS date,
                   u.full_name AS specialist,
                   sp.type AS type,
                   SUM(CASE WHEN b.status IN ('booked','confirmed','completed','no_show')
                            THEN 1 ELSE 0 END) AS booked,
                   SUM(CASE WHEN b.status='completed' THEN 1 ELSE 0 END) AS attended,
                   SUM(CASE WHEN b.status='no_show' THEN 1 ELSE 0 END) AS no_show
            FROM slots s
            JOIN specialists sp ON sp.id=s.specialist_id
            JOIN users u ON u.id=sp.user_id
            LEFT JOIN bookings b ON b.slot_id=s.id
            WHERE substr(s.start_at,1,10) BETWEEN ? AND ?
            GROUP BY substr(s.start_at,1,10), sp.id, u.full_name, sp.type
            ORDER BY date, specialist
        """
        with self.conn_factory() as conn:
            rows = [dict(r) for r in conn.execute(sql, (start, end)).fetchall()]
        for row in rows:
            denominator = row["attended"] + row["no_show"]
            row["no_show_rate"] = round(row["no_show"] * 100 / denominator, 1) if denominator else 0.0
        total_booked = sum(r["booked"] for r in rows)
        total_attended = sum(r["attended"] for r in rows)
        total_no_show = sum(r["no_show"] for r in rows)
        denominator = total_attended + total_no_show
        rate = round(total_no_show * 100 / denominator, 1) if denominator else 0.0
        summary = (
            f"Посещаемость за {start} — {end}: записей — {total_booked}, "
            f"пришли — {total_attended}, не явились — {total_no_show}, "
            f"доля неявок среди завершённых визитов — {rate}%."
        )
        return self._build("attendance", rows, summary, export)

    def slot_load(self, start_date: str | date, end_date: str | date,
                  export: bool = True) -> ReportResult:
        """Загрузка по специалистам; закрытые слоты исключены из доступной ёмкости."""
        start, end = self._period(start_date, end_date)
        sql = """
            SELECT u.full_name AS specialist,
                   ? || ' — ' || ? AS period,
                   COUNT(*) AS total_slots,
                   SUM(CASE WHEN s.status='booked' THEN 1 ELSE 0 END) AS occupied,
                   SUM(CASE WHEN s.status='free' THEN 1 ELSE 0 END) AS free
            FROM slots s
            JOIN specialists sp ON sp.id=s.specialist_id
            JOIN users u ON u.id=sp.user_id
            WHERE substr(s.start_at,1,10) BETWEEN ? AND ?
              AND s.status IN ('free','booked')
            GROUP BY sp.id, u.full_name
            ORDER BY specialist
        """
        with self.conn_factory() as conn:
            rows = [dict(r) for r in conn.execute(sql, (start, end, start, end)).fetchall()]
        for row in rows:
            row["load_percent"] = round(row["occupied"] * 100 / row["total_slots"], 1) if row["total_slots"] else 0.0
        total = sum(r["total_slots"] for r in rows)
        occupied = sum(r["occupied"] for r in rows)
        free = sum(r["free"] for r in rows)
        percent = round(occupied * 100 / total, 1) if total else 0.0
        summary = (
            f"Загрузка слотов за {start} — {end}: всего доступных слотов — {total}, "
            f"занято — {occupied}, свободно — {free}, общая загрузка — {percent}%."
        )
        return self._build("slot_load", rows, summary, export)

    def queue_length(self, start_date: str | date, end_date: str | date,
                     export: bool = True) -> ReportResult:
        """Текущая длина очереди по дате слота и типу специалиста.

        max_length — максимум текущих ожидающих по отдельному слоту в сегменте;
        average_length — среднее число ожидающих на слот сегмента;
        refusals — количество записей со статусом expired.
        Это моментальный срез, а не историческая динамика очереди.
        """
        start, end = self._period(start_date, end_date)
        sql = """
            WITH per_slot AS (
                SELECT s.id AS slot_id,
                       substr(s.start_at,1,10) AS date,
                       sp.type AS specialist_type,
                       SUM(CASE WHEN w.status='waiting' THEN 1 ELSE 0 END) AS waiting_count,
                       SUM(CASE WHEN w.status='expired' THEN 1 ELSE 0 END) AS refusals
                FROM slots s
                JOIN specialists sp ON sp.id=s.specialist_id
                LEFT JOIN waitlist w ON w.slot_id=s.id
                WHERE substr(s.start_at,1,10) BETWEEN ? AND ?
                GROUP BY s.id, substr(s.start_at,1,10), sp.type
            )
            SELECT specialist_type AS slot_or_segment,
                   date,
                   MAX(waiting_count) AS max_length,
                   ROUND(AVG(waiting_count),1) AS average_length,
                   SUM(refusals) AS refusals
            FROM per_slot
            GROUP BY date, specialist_type
            ORDER BY date, slot_or_segment
        """
        with self.conn_factory() as conn:
            rows = [dict(r) for r in conn.execute(sql, (start, end)).fetchall()]
        current_total = sum(r["average_length"] for r in rows)
        refusals = sum(r["refusals"] for r in rows)
        summary = (
            f"Очередь за {start} — {end} (текущий срез): сегментов — {len(rows)}, "
            f"сумма средних длин по сегментам — {self._number(current_total)}, "
            f"отказов/истёкших предложений — {refusals}. "
            "Исторические максимумы и средние из текущей схемы не восстанавливаются."
        )
        return self._build("queue_length", rows, summary, export)

    @staticmethod
    def _parse_details(raw: str | None) -> dict:
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return {"message": str(raw)}
        return parsed if isinstance(parsed, dict) else {"message": str(parsed)}

    @staticmethod
    def _cancellation_actor(role: str | None) -> str:
        if role == "student":
            return "студент"
        if role == "specialist":
            return "специалист"
        return "система"

    @staticmethod
    def _cancellation_reason(details: dict) -> str:
        for key in ("reason", "cancel_reason", "cause", "message"):
            value = details.get(key)
            if value not in (None, ""):
                return str(value)
        return "не указана"

    def cancellations(self, start_date: str | date, end_date: str | date,
                      export: bool = True) -> ReportResult:
        """Отмены по журналу action_log.

        Учитываются события, где action содержит 'cancel' и entity указывает
        на booking(s). actor_id с ролью admin или NULL трактуется как система.
        """
        start, end = self._period(start_date, end_date)
        sql = """
            SELECT l.created_at, l.action, l.entity, l.entity_id, l.details,
                   u.role AS actor_role
            FROM action_log l
            LEFT JOIN users u ON u.id=l.actor_id
            WHERE substr(l.created_at,1,10) BETWEEN ? AND ?
              AND lower(l.action) LIKE '%cancel%'
              AND lower(COALESCE(l.entity,'')) IN ('booking','bookings')
            ORDER BY l.created_at, l.id
        """
        with self.conn_factory() as conn:
            source_rows = [dict(r) for r in conn.execute(sql, (start, end)).fetchall()]
        grouped: dict[tuple[str, str], int] = {}
        for source in source_rows:
            actor = self._cancellation_actor(source["actor_role"])
            reason = self._cancellation_reason(self._parse_details(source["details"]))
            grouped[(actor, reason)] = grouped.get((actor, reason), 0) + 1
        rows = [
            {"period": f"{start} — {end}", "cancelled_by": actor, "count": count, "reason": reason}
            for (actor, reason), count in sorted(grouped.items())
        ]
        total = sum(r["count"] for r in rows)
        by_actor = {actor: sum(r["count"] for r in rows if r["cancelled_by"] == actor)
                    for actor in ("студент", "специалист", "система")}
        summary = (
            f"Отмены за {start} — {end}: всего — {total}; "
            f"студентами — {by_actor['студент']}, специалистами — {by_actor['специалист']}, "
            f"системой/администраторами — {by_actor['система']}."
        )
        return self._build("cancellations", rows, summary, export)

    # Имена, удобные для вызова из handler/service layer.
    report_attendance = attendance
    report_slot_load = slot_load
    report_queue_length = queue_length
    report_cancellations = cancellations


__all__ = ["ReportService", "ReportResult"]
