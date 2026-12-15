"""CSV-импорт пользователей с валидацией, транзакцией и ротацией файлов."""
from __future__ import annotations
import csv
import io
import shutil
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from utils.logging import mask_details

REQUIRED_COLUMNS = ("full_name", "course", "stream", "role", "messenger_id")
VALID_ROLES = {"student", "specialist", "admin"}

class InvalidCSVError(ValueError):
    code = "INVALID"
    def __init__(self, message: str, line_no: int | None = None):
        self.line_no = line_no
        super().__init__(f"INVALID: {message}" + (f" (строка {line_no})" if line_no else ""))

@dataclass
class Row:
    full_name: str
    course: str
    stream: str
    role: str
    messenger_id: str
    time_user_id: str = ""
    specialist_type: str = ""
    line_no: int = 0

@dataclass
class ValidationReport:
    errors: list[tuple[int, str]] = field(default_factory=list)
    valid_rows: list[Row] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return len(self.errors)

    @property
    def error_examples(self) -> list[tuple[int, str]]:
        return self.errors[:5]

@dataclass
class UploadLog:
    filename: str
    total: int
    added: int
    updated: int
    errors: int
    error_examples: list[tuple[int, str]] = field(default_factory=list)

class ListService:
    def __init__(self, repo_users, repo_specialists, repo_logs, uploads_dir,
                 conn_factory: Callable[[], AbstractContextManager] | None = None):
        self.repo_users = repo_users
        self.repo_specialists = repo_specialists
        self.repo_logs = repo_logs
        self.uploads_dir = Path(uploads_dir)
        self.conn_factory = conn_factory

    def parse(self, file_path) -> list[Row]:
        """Разобрать CSV из пути или bytes (UTF-8/UTF-8-BOM)."""
        source = None
        try:
            if isinstance(file_path, (bytes, bytearray)):
                raw_content = bytes(file_path)
                source = io.StringIO(raw_content.decode("utf-8-sig"), newline="")
                self._last_source_path = None
                self._last_source_bytes = raw_content
            else:
                path = Path(file_path)
                self._last_source_path = path
                self._last_source_bytes = None
                source = path.open("r", encoding="utf-8-sig", newline="")
            with source as stream:
                reader = csv.DictReader(stream)
                if not reader.fieldnames:
                    raise InvalidCSVError("CSV пуст или отсутствует строка заголовков", 1)
                missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
                if missing:
                    raise InvalidCSVError("отсутствуют колонки: " + ", ".join(missing), 1)
                rows = []
                for line_no, raw in enumerate(reader, start=2):
                    if None in raw or any(raw.get(c) is None for c in REQUIRED_COLUMNS):
                        raise InvalidCSVError("неверное число колонок", line_no)
                    rows.append(Row(
                        full_name=(raw.get("full_name") or "").strip(),
                        course=(raw.get("course") or "").strip(),
                        stream=(raw.get("stream") or "").strip(),
                        role=(raw.get("role") or "").strip().lower(),
                        messenger_id=(raw.get("messenger_id") or "").strip(),
                        time_user_id=(raw.get("time_user_id") or "").strip(),
                        specialist_type=(raw.get("specialist_type") or "").strip().lower(),
                        line_no=line_no))
                return rows
        except UnicodeDecodeError as exc:
            raise InvalidCSVError("файл должен быть в UTF-8", 1) from exc
        except OSError as exc:
            raise InvalidCSVError(f"не удалось открыть файл: {exc}", 1) from exc
        except csv.Error as exc:
            raise InvalidCSVError(str(exc)) from exc

    def validate(self, rows: Iterable[Row]) -> ValidationReport:
        report = ValidationReport()
        seen: dict[str, int] = {}
        for row in rows:
            errors = []
            if not row.messenger_id:
                errors.append("пустой messenger_id")
            if row.role not in VALID_ROLES:
                errors.append(f"недопустимый role: {row.role}")
            if row.messenger_id and row.messenger_id in seen:
                # Зафиксированная политика импорта: last-wins для дублей внутри файла.
                report.valid_rows = [r for r in report.valid_rows if r.messenger_id != row.messenger_id]
            if row.messenger_id:
                seen[row.messenger_id] = row.line_no
            if errors:
                report.errors.extend((row.line_no, e) for e in errors)
            else:
                report.valid_rows.append(row)
        return report

    def apply(self, rows: Iterable[Row], filename: str | None = None) -> UploadLog:
        rows = list(rows)
        report = self.validate(rows)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        source = getattr(self, "_last_source_path", None)
        filename = Path(source).name if source else (Path(filename).name if filename else "users_upload.csv")
        destination = self.uploads_dir / filename
        if source and Path(source).resolve() != destination.resolve():
            shutil.copy2(source, destination)
        elif getattr(self, "_last_source_bytes", None) is not None:
            destination.write_bytes(self._last_source_bytes)

        added = updated = 0
        if self.conn_factory is None:
            raise ValueError("conn_factory не передан: ListService не знает о слое db")
        with self.conn_factory() as conn:
            present_ids = set()
            for row in report.valid_rows:
                existing = self.repo_users.get_by_messenger_id(row.messenger_id, conn=conn)
                if existing:
                    uid = int(existing["id"])
                    self.repo_users.update_profile(
                        uid, role=row.role, full_name=row.full_name,
                        course=row.course or None, stream=row.stream or None,
                        active=True, conn=conn)
                    updated += 1
                else:
                    uid = self.repo_users.create(
                        row.messenger_id, row.role, row.full_name,
                        row.course or None, row.stream or None, True, conn=conn)
                    added += 1
                present_ids.add(uid)
                if row.time_user_id:
                    self.repo_users.set_time_user_id(uid, row.time_user_id, conn=conn)
                if row.role == "specialist":
                    profile = self.repo_specialists.get_by_user_id(uid, conn=conn)
                    if not profile:
                        kind = row.specialist_type if row.specialist_type in {"mentor", "psychologist"} else "mentor"
                        self.repo_specialists.create(uid, kind, conn=conn)
                elif row.role == "admin":
                    conn.execute("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (uid,))
                else:
                    conn.execute("DELETE FROM specialists WHERE user_id=?", (uid,))
                    conn.execute("DELETE FROM admins WHERE user_id=?", (uid,))
            if present_ids:
                marks = ",".join("?" for _ in present_ids)
                conn.execute(
                    f"UPDATE users SET active=0,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id NOT IN ({marks})",
                    tuple(present_ids))
            else:
                conn.execute("UPDATE users SET active=0,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')")
            conn.execute(
                "INSERT INTO upload_log(filename,total,added,updated,errors) VALUES(?,?,?,?,?)",
                (filename, len(rows), added, updated, report.error_count))
            self.repo_logs.log(None, "lists_uploaded", "users", None, {
                "filename": filename, "total": len(rows), "added": added,
                "updated": updated, "errors": report.error_count}, conn=conn)
        self._rotate()
        return UploadLog(filename, len(rows), added, updated, report.error_count, report.error_examples)

    def _rotate(self):
        files = sorted((f for f in self.uploads_dir.iterdir() if f.is_file()),
                       key=lambda f: (f.stat().st_mtime_ns, f.name), reverse=True)
        for old in files[3:]:
            old.unlink(missing_ok=True)
