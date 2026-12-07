# CU care bot — Telegram-бот записи к специалистам

Корпоративный режим Битрикс24: [подключение](docs/corporate.md) и
[API-контракт](docs/corporate_api.md).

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
Для запуска напрямую через Python экспортируй эти переменные и `DB_PATH`
в окружение оболочки: приложение самостоятельно `.env` не читает.
При запуске через Compose файл загружается автоматически (инструкция ниже).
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

Локальный источник соглашений — раздел «Контракт команды» в `AGENT.md` (не публикуется).

- **Васко** — конфиг, `UserService`, `guard`, `BookingService`, `Result`/`render`, `db/database.py`, `db/repo_users.py`.
- **Кирилл** — `SlotService`, `WaitlistService`, `TestService`, `scheduler_service.py`, тесты.
- **Иван** — схема, `repo_slots/bookings/waitlist/logs`, `seed_admin`.
- **Лев** — HTTP-транспорт `CorporateAdapter`.
- **Вова** — `bot/main.py`, `TelegramAdapter`, `keyboards`, `handlers/*`, UI.

## Что готово

- Схема БД: 9 таблиц + 5 индексов, `CHECK`, `created_at/updated_at`.
- Репозитории, `seed_admin`, `init_db`.
- Сервисы: `UserService`, `BookingService`, `SlotService` (включая async `close` с каскадом и уведомлениями), `WaitlistService` (включая атомарный `offer_next` с `BEGIN IMMEDIATE`).
- Handlers всех ролей, FSM, `guard` + `ACTION_ROLES`, middleware сериализации и восстановления сессии.
- Адаптеры: `TelegramAdapter` и HTTP-транспорт `CorporateAdapter`; мост Dispatcher — в `bot/corporate_runtime.py`. Корпоративный стенд требует отдельного smoke.
- Scheduler-каркас (`services/scheduler_service.py`) — задачи пока логи-заглушки.
- Демо-сид `scripts/seed_demo.py`.
- Рабочие UI-порты: история записей, сохранение `notified`, очередь с позициями и кандидатами, профиль и слоты специалиста, импорт CSV и четыре отчёта.
- Интеграционные тесты `test_real_ports.py`: Dispatcher, реальные порты, сервисы и временный SQLite; подменён только HTTP Telegram.

## Что осталось (P1/P2)

- **Реальные задачи scheduler** (`remind_day_before`, `expire_unconfirmed`, `offer_timeout`, `close_before_hour`).
- **`TestService` Кирилла** отсутствует. Зависимость можно передать через `_init_services(adapter, test_service=...)`; пока доступен явный пропуск.
- Готовый провайдер `/admins` Ивана подключён. После обновлений команды отмена освобождает слот; переход к офферу проверяется интеграционным тестом через явный `WaitlistService.offer_next`.
- **`SlotService.init`** не принимает `adapter` — уведомления при `close` в проде пока не уходят (P1, B6).
- Рефакторинг: `core/lists.py` импортирует `db.*`; два стиля БД; синглтоны вместо DI; дубли `render`; `ACTION_ROLES["menu:queue"]` семантически неверен; ленивый импорт `WaitlistService` в `SlotService.close`.

## Контракты сервисов для UI

Production создаёт `ConnectedStudentPorts` и `ConnectedStaffPorts` в `bot/main.py`.
Портам разрешены вызовы репозиториев; handlers работают через порты и сервисы.
Недостающие выборки вынесены в отдельный `db/repo_ui.py`, SQL остаётся в репозиториях.
ID в портах — внутренние `users.id`/`specialists.id`; даты выдаются в `ZoneInfo(settings.TZ)`.

Точка подключения опроса Кирилла — параметр `test_service` в `ConnectedStudentPorts`:

- `start(user_id)` и `save_answer(user_id, test_id, question_id, answer_index)` возвращают `Result`.
- `OK`: `{test_id, question: {id, text, options: [str, ...]}}`.
- `RECOMMENDATION`: `{recommendation: mentor|psychologist|all}` завершает опрос и задаёт фильтр.
- Необязательный `skip(user_id, test_id)` возвращает `TEST_SKIPPED` или `OK`; без него UI пропускает опрос самостоятельно.
- Сервис отвечает за вопросы, подсчёт и сохранение в `test_results`. В текущей версии его нет: доступен явный пропуск, готовность реального опроса не заявляется.

Провайдер `/admins` Ивана подключается через `admins_provider(actor_id) -> list[dict]`
с `{id, full_name}`. Изменение ролей в UI не предусмотрено. ListService и
ReportService получают фабрику соединений в единой production-сборке.

`tests/test_integration_booking.py` проверяет бронь, историю, отмену, очередь
join/leave и явный оффер на временной SQLite без подмены бизнес-сервисов или портов.
Временный файл нужен потому, что текущие репозитории открывают отдельные соединения:
обычный `:memory:` дал бы им разные БД. Реальный опрос ожидает сервис Кирилла.

Корпоративный запуск выбирает `run_corporate` и пишет `corporate adapter started`.
Подключение polling/webhook, ожидание подтверждений и контракт HTTP-шлюза:
[docs/CORPORATE_ADAPTER.md](docs/CORPORATE_ADAPTER.md). Нативные API платформы и
живой корпоративный smoke этим контрактом не подтверждаются.
Проверка в том же файле запускает main с настоящим CorporateAdapter и локальным
HTTP-сервером; живой корпоративный стенд этим не проверяется.

## Docker Compose

Требуются Docker Engine с Compose v2 и заполненный `.env` рядом с `compose.yaml`.
Compose передаёт его в окружение; сам Python-приложение `.env` не загружает.
Для запуска без Docker переменные нужно экспортировать в оболочке.

```sh
cp .env.example .env
# Укажите реальный BOT_TOKEN и ADMIN_SEED_IDS в .env.
docker compose up -d --build
docker compose logs --tail=100 bot
```

База, отчёты и архивы импорта сохраняются в томе `bot_data`.
В контейнере `DB_PATH` всегда `/app/data/bot.db`, независимо от значения в `.env`.
Образ работает от пользователя без root; секреты, локальные инструкции и БД исключены из build context.

Демо-данные добавлять только в тестовое окружение: ID демонстрационных пользователей
не совпадают с настоящими Telegram ID. Для первичной подготовки тестового стенда:

```sh
docker compose --profile demo run --rm --build seed_demo
docker compose up -d --build
```

Повторный запуск `seed_demo` в тот же день не дублирует данные. Команда `down` сохраняет
том; `down -v` удаляет данные. Фактическая сборка и запуск требуют отдельной проверки
на машине с Docker; эти команды не означают, что стенд уже проверен.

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
