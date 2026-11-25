"""Локальные точки подключения UI Вовы, НЕ дополнение к CONTRACT.md.
Не реализуем чужие сервисы и не обращаемся к репозиториям из handlers.
"""
class StaffPorts:
    def build_report(self, actor_id, kind, start, end):
        # Подключается готовый ReportService; без него — явная зависимость.
        raise NotImplementedError("Сервис отчётов не подключён")

    def specialist_id(self, user_id):
        # Реализовано в ConnectedStaffPorts; None означает отсутствие профиля.
        raise NotImplementedError("Передайте ConnectedStaffPorts")

    def list_slots(self, specialist_id):
        raise NotImplementedError("Передайте ConnectedStaffPorts")

    def import_lists(self, actor_id, filename, content):
        # ЗАГЛУШКА владельца импорта: формат, разбор, валидация и запись в БД.
        # Получает bytes, а не объекты Telegram. Возвращает Result.
        raise NotImplementedError("Обработка файла списков не подключена")

    def list_admins(self, actor_id):
        # ЗАГЛУШКА Ивана: готовый провайдер подключается в ConnectedStaffPorts.
        raise NotImplementedError("Нужен сервис списка администраторов")
