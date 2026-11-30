"""Порты админской части: импорт списков, отчёты и список администраторов."""
from __future__ import annotations

from pathlib import Path

from core.lists import InvalidCSVError
from services.results import Codes


class StaffPorts:
    def __init__(self, *, list_service=None, report_service=None, user_service=None,
                 repo_users=None, repo_specialists=None, repo_slots=None, db_path=None):
        self.list_service = list_service
        self.report_service = report_service
        self.user_service = user_service
        self.repo_users = repo_users
        self.repo_specialists = repo_specialists
        self.repo_slots = repo_slots
        self.db_path = db_path

    def specialist_id(self, user_id):
        if self.repo_specialists is None:
            raise NotImplementedError("repo_specialists не передан в StaffPorts")
        row = self.repo_specialists.get_by_user_id(user_id)
        if not row:
            raise PermissionError("FORBIDDEN")
        return int(row["id"])

    def list_slots(self, specialist_id):
        if self.repo_slots is None:
            raise NotImplementedError("repo_slots не передан в StaffPorts")
        return self.repo_slots.list_by_specialist(specialist_id)

    def import_lists(self, actor_id, filename, content: bytes):
        if self.list_service is None:
            raise NotImplementedError("Импорт списков ещё не подключён")
        if not isinstance(content, (bytes, bytearray)):
            return _result(Codes.INVALID, {"message": "Ожидался CSV-файл"})
        try:
            rows = self.list_service.parse(bytes(content))
            self.list_service.validate(rows)
            upload = self.list_service.apply(rows, filename=Path(filename or "users.csv").name)
            return _result(Codes.UPLOAD_SUCCESS, {
                "filename": upload.filename, "total": upload.total,
                "added": upload.added, "updated": upload.updated,
                "errors": upload.errors, "error_examples": upload.error_examples,
            })
        except InvalidCSVError as exc:
            return _result(Codes.INVALID, {"message": str(exc), "line_no": exc.line_no})
        except Exception:
            import logging
            logging.getLogger(__name__).exception("CSV import failed")
            return _result(Codes.UPLOAD_FAILED, {"message": "Не удалось обработать CSV"})

    def list_admins(self, actor_id):
        if self.repo_users is None or self.user_service is None:
            raise RuntimeError("Зависимости списка администраторов не настроены")
        actor = self.user_service.get_by_id(actor_id)
        if not actor or actor.get("role") != "admin" or not actor.get("active", True):
            raise PermissionError("FORBIDDEN")
        result = []
        for user in self.repo_users.list_by_role("admin", active_only=True):
            mid = str(user.get("messenger_id", ""))
            result.append({
                "id": user["id"], "full_name": user["full_name"],
                "messenger_id": ("***" + mid[-4:]) if mid else "",
            })
        return result


def _result(code, data=None):
    from services.results import Result
    return Result(code, data)