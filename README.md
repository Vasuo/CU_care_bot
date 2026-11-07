# CU care bot — Telegram-бот записи к специалистам

Прототип: запись студентов к наставникам и психологам через Telegram-бота.
Python 3.11+, aiogram 3.x, SQLite (WAL), unittest.

## Быстрый старт

```cmd
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env
python app.py
```

Заполни `.env` (`BOT_TOKEN`, `ADMIN_SEED_IDS`) — пример в `.env.example`.
Без настоящего токена запуск завершится понятным сообщением.

## Проверка

```cmd
python -B run_tests.py -v
```

Сейчас: **62 теста OK** (UI, сервисы, репозитории, scheduler).
CI: `.github/workflows/tests.yml`.

## Структура

- `app.py` — точка запуска.
- `bot/main.py` — сборка Dispatcher, DI сервисов, `init_db`, `seed_admins`.
- `handlers/` — `common`, `student`, `specialist`, `admin`, `student_ports`.
- `messenger/` — `adapters` (Telegram / Corporate), `keyboards`, `student_view`.
- `services/` — `settings`, `results`, `user/booking/slot/waitlist`, `scheduler`.
- `core/` — модели и enum'ы.
- `db/` — `database.py`, `schema.sql`, `repo_*`, `seed_admin.py`.
- `schema.sql` (корень) — копия `db/schema.sql` для тестов.
- `tests/` — unittest: UI, сервисы, репозитории, scheduler.

## Зоны ответственности (CONTRACT.md)

- **Васко** — конфиг, `UserService`, `guard`, `BookingService`, `Result`/`render`, `db/database.py`, `db/repo_users.py`.
- **Кирилл** — `SlotService`, `WaitlistService`, `scheduler_service.py`, тесты.
- **Иван** — схема, `repo_slots/bookings/waitlist/logs`, `seed_admin`.
- **Лев** — `CorporateAdapter` (пока заглушка, вне v1).
- **Вова** — `bot/main.py`, `TelegramAdapter`, `keyboards`, `handlers/*`, UI студента.

## Что готово

**H1:**
- скелет, модели, конфиг;
- `UserService`, `guard`, `Result`/`render`, `Database`;
- репозитории Ивана, схема с индексами, `seed_admins`, `init_db`;
- каркас aiogram, меню по ролям, восстановление сессии;
- CI.

**H2 (UI):**
- тест-опрос (UI) → фильтры → слоты с пагинацией → комментарий → запись;
- «Мои записи»: отмена, повтор, `resend_if_not_notified`;
- «Очередь»: join/leave, позиция.

**H2 (сервисы):**
- `BookingService` — book/cancel/confirm/decline/notified, `release` при сбое;
- `SlotService` — create/list/close с каскадом;
- `WaitlistService` — join/leave/offer_next/expire/position.

## Что осталось

- **Васко:** `TestService` и рабочий `StudentPorts` (`start_test`, `answer_test`, `list_bookings`, `set_notified`, `list_queue`, `queue_candidates`). Без них экраны студента в бою показывают «ожидает подключения».
- **Иван:** `ListService` — CSV: парсер, валидация, apply, `upload_log`, `uploads/`.
- **Кирилл:** реальные джобы в `scheduler.register_defaults` (напоминания, таймауты, закрытие за час); `SlotService.close` — async `notify`.
- **Вова:** admin-сценарии (upload, bulk_create, отчёты, `/admins`) — каркас.
- **Лев:** `CorporateAdapter` (вне v1).

## Документы

- `CONTRACT.md` — зоны, сигнатуры, правила.
- `STUDENT_WORKFLOWS.md` — сценарии студента и ожидаемые API (`StudentPorts`).
- `.env.example` — переменные окружения.