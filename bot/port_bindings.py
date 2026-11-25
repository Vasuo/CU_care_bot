"""Порты UI Вовы: готовые сервисы и репозитории, без SQL здесь."""
from dataclasses import asdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from core.lists import InvalidCSVError
from handlers.staff_ports import StaffPorts
from handlers.student_ports import StudentPorts
from services.results import Codes, Result
from services.waitlist_service import WaitlistService


class ConnectedStudentPorts(StudentPorts):
    def __init__(self, ui_repo=None, bookings=None, *, tz="Europe/Moscow", test_service=None):
        self.ui_repo = ui_repo
        self.bookings = bookings
        self.tz = ZoneInfo(tz)
        # ЗАГЛУШКА зависимости Кирилла: реализацию TestService не создаём за него.
        self.test_service = test_service

    def start_test(self, user_id):
        if self.test_service is None:
            return super().start_test(user_id)
        return self.test_service.start(user_id)

    def answer_test(self, user_id, test_id, question_id, answer_index):
        if self.test_service is None:
            return super().answer_test(user_id, test_id, question_id, answer_index)
        return self.test_service.save_answer(user_id, test_id, question_id, answer_index)

    def skip_test(self, user_id, test_id):
        skip = getattr(self.test_service, "skip", None)
        return skip(user_id, test_id) if skip else Result(Codes.TEST_SKIPPED)

    def list_bookings(self, user_id):
        return [local_times(row, self.tz) for row in self.ui_repo.list_bookings(user_id)]

    def set_notified(self, booking_id, user_id, value):
        row = self.bookings.get_by_id(booking_id)
        if row is None:
            return Result(Codes.NOT_FOUND)
        if row["student_id"] != user_id:
            return Result(Codes.FORBIDDEN)
        return Result(Codes.OK if self.bookings.set_notified(booking_id, value) else Codes.NOT_FOUND)

    def list_queue(self, user_id):
        rows = []
        for entry in WaitlistService.list_my(user_id):
            row = asdict(entry)
            if row["status"] not in {"waiting", "offered"}:
                continue
            details = self.ui_repo.slot_details(row["slot_id"])
            if details is None:
                continue
            rows.append(local_times({**details, **row,
                "position": WaitlistService.my_position(row["slot_id"], user_id)}, self.tz))
        return sorted(rows, key=lambda row: (row["start_at"], row["id"]))

    def queue_candidates(self, filters):
        return [local_times(row, self.tz) for row in self.ui_repo.list_booked(filters)]


def local_times(row, tz):
    row = dict(row)
    for field in ("start_at", "end_at"):
        if field not in row:
            continue
        value = row[field]
        date = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
        row[field] = (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).astimezone(tz)
    return row


class ConnectedStaffPorts(StaffPorts):
    def __init__(self, list_service, report_service, *, specialists=None, slots=None,
                 tz="Europe/Moscow", admins_provider=None):
        self.list_service = list_service
        self.report_service = report_service
        self.specialists = specialists
        self.slots = slots
        self.tz = ZoneInfo(tz)
        # ЗАГЛУШКА зависимости Ивана: list_admins подключается готовым провайдером.
        self.admins_provider = admins_provider

    def specialist_id(self, user_id):
        row = self.specialists.get_by_user_id(user_id)
        return row["id"] if row else None

    def list_slots(self, specialist_id):
        return sorted((local_times(row, self.tz) for row in self.slots.list_by_specialist(specialist_id)),
                      key=lambda row: (row["start_at"], row["id"]))

    def list_admins(self, actor_id):
        if self.admins_provider is None:
            return super().list_admins(actor_id)
        return self.admins_provider(actor_id)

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
