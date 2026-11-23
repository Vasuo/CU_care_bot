"""Подключение готовых сервисов к UI. Без SQL и новых API владельцев."""
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from core.lists import InvalidCSVError
from handlers.staff_ports import StaffPorts
from handlers.student_ports import StudentPorts
from services.results import Codes, Result
from services.waitlist_service import WaitlistService


class ConnectedStudentPorts(StudentPorts):
    def list_queue(self, user_id):
        return [asdict(row) for row in WaitlistService.list_my(user_id)]


class ConnectedStaffPorts(StaffPorts):
    def __init__(self, list_service, report_service):
        self.list_service = list_service
        self.report_service = report_service

    def import_lists(self, actor_id, filename, content):
        if not filename or Path(filename).suffix.lower() != ".csv":
            return Result(Codes.INVALID)
        # Не используем присланное имя как путь и не оставляем исходный файл в /tmp.
        with TemporaryDirectory(prefix="cu-import-") as temp:
            source = Path(temp) / f"upload-{uuid4().hex}.csv"
            source.write_bytes(content)
            try:
                rows = self.list_service.parse(source)
                validation = self.list_service.validate(rows)
                # apply трактует список как полный снимок. Пустой/ошибочный
                # файл не должен деактивировать пользователей.
                if not rows or validation.error_count:
                    return Result(Codes.INVALID)
                result = self.list_service.apply(rows)
            except InvalidCSVError:
                return Result(Codes.INVALID)
        return Result(Codes.UPLOAD_SUCCESS, {
            "added": result.added, "updated": result.updated, "errors": result.errors,
        })

    def build_report(self, actor_id, kind, start, end):
        if kind not in {"attendance", "slot_load", "queue_length", "cancellations"}:
            return Result(Codes.INVALID)
        try:
            report = getattr(self.report_service, kind)(start, end)
        except ValueError:
            return Result(Codes.INVALID)
        return Result(Codes.OK, {"summary": report.summary, "csv_path": report.csv_path})
