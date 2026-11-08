# CONTRACT — соглашения команды CU_care_bot

## Зоны ответственности

| Зона | Кто | Файлы |
|---|---|---|
| Конфиг, UserService, guard, BookingService, render | Васко | `services/settings.py`, `services/user_service.py`, `services/results.py`, `services/booking_service.py`, `db/database.py`, `db/repo_users.py` |
| SlotService, WaitlistService, тесты | Кирилл | `core/slots.py`, `services/slot_service.py`, `services/waitlist_service.py`, `tests/conftest.py` |
| Схема, repo_slots/bookings/waitlist/logs | Иван | `schema.sql`, `db/repo_slots.py`, `db/repo_bookings.py`, `db/repo_waitlist.py`, `db/repo_logs.py` |
| CorporateAdapter | Лев | `messenger/adapters.py` (класс `CorporateAdapter`) |
| TG-бот, handlers, keyboards | Вова | `bot/main.py`, `messenger/adapters.py` (`TelegramAdapter`), `messenger/keyboards.py`, `handlers/*` |

## Database API (`db/database.py`, пишет Васко)

```python
db = Database(db_path)
db.execute(sql, params=())        # -> None
db.fetchone(sql, params=())       # -> dict | None
db.fetchall(sql, params=())       # -> list[dict]
db.executemany(sql, rows)         # -> None
```

- SQLite, WAL, `row_factory = sqlite3.Row`.
- `messenger_id` в БД — `TEXT`, наружу из `repo_users` — `int`. Конвертация внутри репозитория.

## Сигнатуры репозиториев (Иван)

### `db/repo_slots.py`
- `try_book(slot_id: int) -> bool` — атомарный `UPDATE slots SET status='booked' WHERE id=? AND status='free'`, `rowcount==1`.
- `list_free(**filters) -> list[dict]` — фильтры: `specialist_type`, `specialist_id`, `from_at`, `to_at`.
- `create(**kw) -> int`
- `edit(slot_id, start_at, end_at) -> bool`
- `delete(slot_id) -> bool` — удаляет только `free`.
- `get_by_id(slot_id) -> dict | None`
- `list_by_specialist(specialist_id, period) -> list[dict]`
- `bulk_insert(slots) -> list[int]` — весь пакет в одной транзакции.
- `close(slot_id: int) -> bool`
- `get(slot_id: int) -> dict | None`
- `release(slot_id: int) -> bool` — атомарный `UPDATE slots SET status='free' WHERE id=? AND status='booked'`, `rowcount==1`. Нужно для компенсации в `BookingService.book` при сбое вставки брони.

### `db/repo_bookings.py`
- `insert(**kw) -> int`
- `get_active_by_student(student_id: int, slot_id: int) -> dict | None`
- `list_active_by_slot(slot_id: int) -> list[dict]`
- `list_not_notified(student_id: int) -> list[dict]`
- `update_status(booking_id: int, status: str) -> bool`
- `set_notified(booking_id: int, value: bool) -> bool`

### `db/repo_waitlist.py`
- `list_by_slot_ordered(slot_id: int) -> list[dict]` — `ORDER BY created_at`.
- `insert(**kw) -> int`
- `update_status(entry_id: int, status: str) -> bool`
- `my_position(slot_id: int, student_id: int) -> int | None` — вычисляемая.

### `db/repo_logs.py`
- `log_action(actor_id: int | None, action: str, entity: str | None, entity_id: int | None, details: str | None) -> None`
- `list_uploads(limit: int = 10) -> list[dict]`

## Индексы (Иван, в `schema.sql`)

```sql
CREATE INDEX IF NOT EXISTS idx_slots_status_start ON slots(status, start_at);
CREATE INDEX IF NOT EXISTS idx_slots_specialist_start ON slots(specialist_id, start_at);
CREATE INDEX IF NOT EXISTS idx_bookings_slot_status ON bookings(slot_id, status);
CREATE INDEX IF NOT EXISTS idx_bookings_student_status ON bookings(student_id, status);
CREATE INDEX IF NOT EXISTS idx_waitlist_slot_status ON waitlist(slot_id, status);
```

## Контракт сервисов (Васко)

- `UserService.get_by_messenger_id(messenger_id: int) -> dict | None` — сигнатура **не меняется** (тесты Вовы патчат её).
- `render(code: str, data: dict | None) -> str` — единственный источник пользовательских текстов ошибок.
- `Result(code, data, error_message)` — бизнес-отказы через `code`, не исключения.

## Правила

1. Единственный источник `ResultCode` — `services/results.py`.
2. Сервисы не импортируют `messenger/` и `handlers/`.
3. Handler не ходит в репозиторий напрямую.
4. Все тексты ошибок — только через `render()`.

## PR checklist: слоты

- [ ] `core/slots.py` не импортирует `messenger/` или `handlers/` и возвращает DTO/коды, не тексты.
- [ ] `try_book` выполняет один условный `UPDATE` без предварительного `SELECT`; два вызова дают `True`, затем `False`.
- [ ] `EXPLAIN QUERY PLAN` для списка свободных слотов использует `idx_slots_status_start`.
- [ ] `EXPLAIN QUERY PLAN` для слотов специалиста использует `idx_slots_specialist_start`.
- [ ] Создание/удаление/редактирование и `bulk_create` покрыты unit-тестами.
