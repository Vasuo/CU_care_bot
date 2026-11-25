# CU care bot — Telegram-бот записи к специалистам

Прототип: запись студентов к наставникам и психологам через Telegram-бота.
Python 3.11+, aiogram 3.x, SQLite (WAL), unittest.

## Быстрый старт (локально)

```cmd
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env
python app.py
```

Заполни `.env` (`BOT_TOKEN`, `ADMIN_SEED_IDS`) — пример в `.env.example`.
Без настоящего токена запуск завершится понятным сообщением.

Демо-данные (1 наставник, 1 психолог, 1 студент, 70 слотов на 7 дней):

```cmd
python -m scripts.seed_demo
```

Сид идемпотентен, `BOT_TOKEN` ему не нужен — только `DB_PATH` (по умолчанию `data/bot.db`).

## Проверка

```cmd
python -B run_tests.py -v
```

Набор проверяет UI, сервисы, репозитории, scheduler и интеграцию `offer_next` на реальном SQLite.
CI: `.github/workflows/tests.yml`.

## Структура

- `app.py` — точка запуска.
- `bot/main.py` — сборка Dispatcher, DI сервисов, `init_db`, `seed_admins`.
- `handlers/` — `common`, `student`, `specialist`, `admin`, `student_ports`, `staff_ports`.
- `messenger/` — `adapters` (Telegram / Corporate), `keyboards`, `student_view`, `staff_view`.
- `services/` — `settings`, `results`, `user/booking/slot/waitlist`, `scheduler`.
- `core/` — модели и доменные сервисы (`slots`, `waitlist`, `lists`, `reports`).
- `db/` — `database.py`, `schema.sql`, `repo_*`, `seed_admin.py`.
- `scripts/seed_demo.py` — демо-сид.
- `tests/` — unittest: UI, сервисы, репозитории, scheduler, интеграция.

## Зоны ответственности

Локальный источник соглашений — `project_rules/CONTRACT.md` (не публикуется).

- **Васко** — конфиг, `UserService`, `guard`, `BookingService`, `Result`/`render`, `db/database.py`, `db/repo_users.py`.
- **Кирилл** — `SlotService`, `WaitlistService`, `scheduler_service.py`, тесты.
- **Иван** — схема, `repo_slots/bookings/waitlist/logs`, `seed_admin`.
- **Лев** — `CorporateAdapter` (заглушка, вне v1).
- **Вова** — `bot/main.py`, `TelegramAdapter`, `keyboards`, `handlers/*`, UI.

## Что готово

- Схема БД: 9 таблиц + 5 индексов, `CHECK`, `created_at/updated_at`.
- Репозитории, `seed_admin`, `init_db`.
- Сервисы: `UserService`, `BookingService`, `SlotService` (включая async `close` с каскадом и уведомлениями), `WaitlistService` (включая атомарный `offer_next` с `BEGIN IMMEDIATE`).
- Handlers всех ролей, FSM, `guard` + `ACTION_ROLES`, middleware сериализации и восстановления сессии.
- Адаптеры: `TelegramAdapter` (рабочий), `CorporateAdapter` (заглушка).
- Scheduler-каркас (`services/scheduler_service.py`) — задачи пока логи-заглушки.
- Демо-сид `scripts/seed_demo.py`.
- Тесты: 98 unittest, включая интеграционный `test_repo_waitlist_integration.py` на реальном SQLite.

## Что осталось (P1/P2)

- **`TestService`** — тест-опрос 4–5 вопросов (UI есть, бизнеса нет).
- **Реальные задачи scheduler** (`remind_day_before`, `expire_unconfirmed`, `offer_timeout`, `close_before_hour`).
- **`ListService`** подключить к `StaffPorts.import_lists` (сейчас `NotImplementedError`).
- **`ReportService`** подключить к `admin:reports` (сейчас заглушка).
- **`StudentPorts`**: `start_test`, `answer_test`, `list_bookings`, `set_notified`, `list_queue`, `queue_candidates` — `NotImplementedError`.
- **`StaffPorts`**: `specialist_id`, `list_slots`, `import_lists`, `list_admins` — `NotImplementedError`.
- **`SlotService.init`** не принимает `adapter` — уведомления при `close` в проде пока не уходят (P1, B6).
- Рефакторинг: `core/lists.py` импортирует `db.*`; два стиля БД; синглтоны вместо DI; дубли `render`; `ACTION_ROLES["menu:queue"]` семантически неверен; ленивый импорт `WaitlistService` в `SlotService.close`.

## Деплой (VPS, Ubuntu)

1. `apt update && apt install -y python3-venv git`
2. `mkdir -p /opt/project/data`
3. С локальной машины: `scp -r CU_care_bot/* root@IP:/opt/project/`
4. `cd /opt/project && python3 -m venv venv && venv/bin/pip install -r requirements.txt`
5. `/etc/tgbot.env`:
   ```
   BOT_TOKEN=...
   DB_PATH=/opt/project/data/bot.db
   ADMIN_SEED_IDS=...
   TZ=Europe/Moscow
   ```
6. `DB_PATH=/opt/project/data/bot.db venv/bin/python -m scripts.seed_demo`
7. `/etc/systemd/system/tgbot.service`:
   ```ini
   [Unit]
   Description=CU Care Bot
   After=network.target

   [Service]
   WorkingDirectory=/opt/project
   ExecStart=/opt/project/venv/bin/python app.py
   EnvironmentFile=/etc/tgbot.env
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   ```
8. `systemctl daemon-reload && systemctl enable --now tgbot`
9. `journalctl -u tgbot -f`

**Важно:** `DB_PATH` — абсолютный путь. Относительный (`data/bot.db`) при systemd создаст БД не там.

## Smoke-чеклист в Telegram

1. `/start` → меню.
2. «Записаться» → «Пропустить» → фильтры → «Применить» → слоты из сида.
3. Слот → «Без комментария» → «Вы записаны».
4. «Мои записи» → запись видна.
5. Очередь: студент A занял слот → студент B встал в очередь → A отменил → B получил оффер.

## Документы

Задания, правила работы и контракты — в локальной `project_rules/` (не коммитится).
`.env.example` — пример переменных окружения.

## Резервное копирование SQLite

Ручной запуск: `python -m scripts.backup_db`.

По умолчанию источник — `DB_PATH`, каталог — `backups/`, хранится 7 последних копий.
Параметры можно изменить через `BACKUP_DIR` и `BACKUP_KEEP`.

Пример cron на сервере (ежедневно в 03:00):
```cron
0 3 * * * cd /opt/project && /opt/project/venv/bin/python -m scripts.backup_db >> /var/log/cubot_backup.log 2>&1
```

В Docker каталог `backups/` необходимо подключить как постоянный volume:
```yaml
volumes:
  - ./data:/app/data
  - ./backups:/app/backups
```
Для восстановления остановите бота, сохраните текущую БД отдельно и замените файл `DB_PATH` проверенной резервной копией.
