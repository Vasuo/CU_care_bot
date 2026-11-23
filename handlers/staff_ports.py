"""Локальные точки подключения UI Вовы, НЕ дополнение к CONTRACT.md.
Не реализуем чужие сервисы и не обращаемся к репозиториям из handlers.
"""
class StaffPorts:
    def build_report(self, actor_id, kind, start, end):
        # Подключается готовый ReportService; без него — явная зависимость.
        raise NotImplementedError("Сервис отчётов не подключён")

    def specialist_id(self, user_id):
        # ЗАГЛУШКА Васко/Кирилла: users.id -> specialists.id (это разные id).
        raise NotImplementedError("Нужен сервис определения специалиста")

    def list_slots(self, specialist_id):
        # ЗАГЛУШКА Кирилла: сервисный список всех своих слотов, включая booked/closed.
        raise NotImplementedError("Нужен сервис списка слотов специалиста")

    def import_lists(self, actor_id, filename, content):
        # ЗАГЛУШКА владельца импорта: формат, разбор, валидация и запись в БД.
        # Получает bytes, а не объекты Telegram. Возвращает Result.
        raise NotImplementedError("Обработка файла списков не подключена")

    def list_admins(self, actor_id):
        # ЗАГЛУШКА Васко: только чтение; изменение ролей не входит в текущую задачу.
        raise NotImplementedError("Нужен сервис списка администраторов")
