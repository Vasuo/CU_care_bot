"""Неподключённые зависимости Вовы: НЕ API сервисов из CONTRACT.md.

Пока владельцы не добавят сервисные методы, вызывается явная заглушка.
В тестах передаётся fake через create_dispatcher(student_ports=...).
Строки для UI должны содержать id, slot_id, start_at, specialist, specialist_type,
status; записи дополнительно notified. user_id здесь — внутренний id студента.
"""
class StudentPorts:
    def list_bookings(self, user_id):
        raise NotImplementedError("Нужен сервисный API списка записей")

    def set_notified(self, booking_id, user_id, value):
        raise NotImplementedError("Нужен сервисный API notified с проверкой владельца")

    def list_queue(self, user_id):
        raise NotImplementedError("Нужен сервисный API списка очереди")

    def queue_candidates(self, filters):
        raise NotImplementedError("Нужен сервисный API слотов для очереди")
