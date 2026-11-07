"""Неподключённые зависимости Вовы: НЕ API сервисов из CONTRACT.md.

Пока владельцы не добавят сервисные методы, вызывается явная заглушка.
В тестах передаётся fake через create_dispatcher(student_ports=...).
Строки для UI должны содержать id, slot_id, start_at, specialist, specialist_type,
status; записи дополнительно notified. user_id здесь — внутренний id студента.
"""
class StudentPorts:
    def start_test(self, user_id):
        """ЗАГЛУШКА Васко: запуск TestService, без расчётов в handler.

        Локальное ожидание UI (ещё не контракт): Result(OK, {test_id,
        question: {id, text, options: [str, ...]}}) либо RECOMMENDATION.
        """
        raise NotImplementedError("Васко: TestService.start пока не подключён")

    def answer_test(self, user_id, test_id, question_id, answer_index):
        """ЗАГЛУШКА Васко: следующий вопрос или Result(RECOMMENDATION,
        {recommendation: mentor|psychologist|all}). Алгоритм принадлежит сервису.
        """
        raise NotImplementedError("Васко: приём ответа TestService не подключён")

    def list_bookings(self, user_id):
        # ЗАГЛУШКА: сервисный список Васко; запросы БД реализует Иван.
        raise NotImplementedError("Нужен сервисный API списка записей")

    def set_notified(self, booking_id, user_id, value):
        # ЗАГЛУШКА: API Васко, обновление в репозитории Ивана.
        raise NotImplementedError("Нужен сервисный API notified с проверкой владельца")

    def list_queue(self, user_id):
        # ЗАГЛУШКА: список через WaitlistService Кирилла, без SQL здесь.
        raise NotImplementedError("Нужен сервисный API списка очереди")

    def queue_candidates(self, filters):
        # ЗАГЛУШКА: получение кандидатов через сервис Кирилла.
        raise NotImplementedError("Нужен сервисный API слотов для очереди")
