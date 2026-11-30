"""Порты студенческих сценариев.

Строки для UI содержат id, slot_id, start_at, specialist, specialist_type,
status; записи дополнительно notified. user_id — внутренний id студента.

start_test/answer_test — заглушки до подключения TestService (Кирилл).
"""
from __future__ import annotations


class StudentPorts:
    def __init__(self, *, repo_bookings=None, repo_waitlist=None,
                 repo_slots=None, waitlist_service=None, booking_service=None):
        self.repo_bookings = repo_bookings
        self.repo_waitlist = repo_waitlist
        self.repo_slots = repo_slots
        self.waitlist_service = waitlist_service
        self.booking_service = booking_service

    def start_test(self, user_id):
        raise NotImplementedError("TestService (Кирилл) не подключён")

    def answer_test(self, user_id, test_id, question_id, answer_index):
        raise NotImplementedError("TestService (Кирилл) не подключён")

    def list_bookings(self, user_id):
        if self.repo_bookings is None:
            raise NotImplementedError("repo_bookings не передан в StudentPorts")
        return self.repo_bookings.list_by_student(user_id)

    def set_notified(self, booking_id, user_id, value):
        if self.repo_bookings is None:
            raise NotImplementedError("repo_bookings не передан в StudentPorts")
        row = self.repo_bookings.get_by_id(booking_id)
        if not row or int(row["student_id"]) != int(user_id):
            return False
        return self.repo_bookings.set_notified(booking_id, bool(value))

    def list_queue(self, user_id):
        if self.repo_waitlist is None:
            raise NotImplementedError("repo_waitlist не передан в StudentPorts")
        return self.repo_waitlist.list_my(user_id)

    def queue_candidates(self, filters):
        if self.repo_slots is None:
            raise NotImplementedError("repo_slots не передан в StudentPorts")
        return self.repo_slots.list_waitlist_candidates(filters)