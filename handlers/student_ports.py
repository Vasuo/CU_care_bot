"""Интерфейс портов UI; рабочая реализация — bot.port_bindings.

Базовые заглушки используются без DI и в изолированных тестах handlers.
Production получает ConnectedStudentPorts с реальными репозиториями.
Строки для UI должны содержать id, slot_id, start_at, specialist, specialist_type,
status; записи дополнительно notified. user_id здесь — внутренний id студента.
"""
class StudentPorts:
    def __init__(self, test_service=None):
        self.test_service = test_service

    def start_test(self, user_id):
        """ЗАГЛУШКА Кирилла: запуск TestService, без расчётов в handler.

        Отменено заказчиком. Путь сохранён как точка расширения: контракт не
        изменился — Result(OK, {test_id, question: {id, text, options: [str, ...]}})
        либо RECOMMENDATION; достаточно передать test_service в конструктор.
        """
        service = getattr(self, "test_service", None)
        if service is None:
            raise NotImplementedError("Кирилл: TestService.start пока не подключён")
        return service.start(user_id)

    def answer_test(self, user_id, test_id, question_id, answer_index):
        """ЗАГЛУШКА Кирилла: следующий вопрос или Result(RECOMMENDATION,
        {recommendation: mentor|psychologist|all}). Алгоритм принадлежит сервису.
        """
        service = getattr(self, "test_service", None)
        if service is None:
            raise NotImplementedError("Кирилл: приём ответа TestService не подключён")
        return service.save_answer(user_id, test_id, question_id, answer_index)

    def list_bookings(self, user_id):
        raise NotImplementedError("Передайте ConnectedStudentPorts")

    def set_notified(self, booking_id, user_id, value):
        raise NotImplementedError("Передайте ConnectedStudentPorts")

    def list_queue(self, user_id):
        raise NotImplementedError("Передайте ConnectedStudentPorts")

    def queue_candidates(self, filters):
        raise NotImplementedError("Передайте ConnectedStudentPorts")