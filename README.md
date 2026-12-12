# CU care bot — Telegram-бот записи к специалистам

Корпоративный режим:
- **Time (`time-messenger.ru`, API v4):** [подключение и настройка](docs/time.md).
- **Битрикс24 (`imbot.v2`):** [подключение](docs/corporate.md) и [API-контракт](docs/corporate_api.md).
- **Общий HTTP-шлюз (`gateway`):** [контракт](docs/CORPORATE_ADAPTER.md).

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

Набор включает **200 тестов** (после добавления нативного адаптера Time; ранее 98 → 184 → 194) и проверяет UI, сервисы, репозитории, 5 задач scheduler, корпоративный HTTP-шлюз, нативный протокол Битрикс24, нативный адаптер Time API v4 и интеграцию `offer_next` на реальном SQLite.
CI: `.github/workflows/tests.yml` (последний прогон на `main` — `success`).

Локальный smoke корпоративного режима (без реального стенда):

```cmd
python scripts/corp_mock.py --port 8099 --user-id 5232862031 --text "/start" --token test
```

В другом терминале запустить `app.py` с `MESSENGER=corporate`, `CORP_URL=http://127.0.0.1:8099`, `CORP_TOKEN=test`, `CORP_UPDATE_MODE=poll` и подготовленной БД (`scripts/seed_demo.py`). Подробности — в [docs/SMOKE.md](docs/SMOKE.md).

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
- Сервисы: `UserService`, атомарный `BookingService` (бронирование слота и вставка записи в одной транзакции, идемпотентная отмена), `SlotService` (включая async `close` с каскадом и уведомлениями), `WaitlistService` (атомарный `offer_next` с `BEGIN IMMEDIATE`).
- 5 реальных задач scheduler (`services/scheduler_service.py`): `remind_day_before`, `expire_unconfirmed`, `offer_timeout`, `close_before_hour`, `cleanup_offers` с маппингом `users.id -> messenger_id` и идемпотентностью.
- Handlers всех ролей, FSM, `guard` + `ACTION_ROLES`, middleware сериализации и восстановления сессии.
- Рабочие UI-порты (`ConnectedStudentPorts`, `ConnectedStaffPorts`, `db/repo_ui.py`): история записей, сохранение `notified`, очередь с позициями и кандидатами, профиль и слоты специалиста, импорт CSV, 4 отчёта, `/admins`.
- Корпоративный транспорт: нативный адаптер **Time API v4** (`CORP_PROTOCOL=time`, WebSocket `/api/v4/websocket` + webhook кнопок `/time/action` + REST `/api/v4/posts`, `/api/v4/files`), общий HTTP-шлюз (`CORP_PROTOCOL=gateway`) и Битрикс24 `imbot.v2` (`CORP_PROTOCOL=bitrix_bot`), мост Dispatcher в `bot/corporate_runtime.py`, локальный mock-шлюз `scripts/corp_mock.py`.
- Демо-сид `scripts/seed_demo.py` и резервное копирование `scripts/backup_db.py`.
- 200 автотестов (`run_tests.py -v`), включая интеграционные тесты на реальных портах и временной SQLite.

## Что осталось

- **Живой корпоративный стенд не проверен:** регистрация бота, получение токена и live smoke на реальном инстансе **Time** (или Битрикс24).
- **Тест-опрос отменён заказчиком** в v1 — в UI оставлена явная заглушка с кнопкой пропуска; точка DI (`test_service`) сохранена на будущее.
- **Ручной smoke в живом Telegram и проверка Docker на хосте с Docker Engine** (см. чеклист в [docs/SMOKE.md](docs/SMOKE.md)).

## Ограничения v1

- **Только психолог:** в v1 запись к наставникам отключена, доступна запись только к психологу.
- **Файлы в корпоративном режиме:** отправка CSV-отчётов поддерживается в Telegram и в нативном адаптере **Time** (`/api/v4/files`); в режимах `gateway` и `bitrix_bot` файлы не отправляются.
- **Только личные чаты:** групповые чаты и каналы в корпоративном транспорте отклоняются.
- **Реальные ID сообщений в `gateway`-режиме:** `send_message` возвращает `bool`, настоящий `message_id` шлюз не отдаёт (в `time` и `bitrix_bot` реальные ID сообщений и снятие кнопок поддерживаются).
- **Один вуз и `MemoryStorage`:** FSM хранится в памяти процесса (при рестарте сессия сбрасывается с уведомлением «сессия прервана, начните заново»).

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
Compose передаёт его в окружение через `env_file: .env`; само Python-приложение `.env` не загружает.
Для запуска без Docker переменные нужно экспортировать в оболочке.

```sh
cp .env.example .env
# Укажите реальный BOT_TOKEN и ADMIN_SEED_IDS в .env.
docker compose build
docker compose --profile demo run --rm seed_demo
docker compose up -d
docker compose logs --tail=50 bot
```

- Контейнер работает от непривилегированного пользователя `bot` (uid `10001`), не `root`.
- База, отчёты и архивы импорта сохраняются в именованном томе `bot_data`, в контейнере `DB_PATH=/app/data/bot.db`.
- В build context (`.dockerignore`) исключены `.env`, `*.db`, `tests/`, `docs/`, секреты и локальные архивы.
- Профиль `demo` (`seed_demo`) добавлять только в тестовое окружение; повторный запуск идемпотентен.
- `docker compose down` сохраняет том `bot_data`; `docker compose down -v` удаляет том с данными.
- *Примечание:* Compose v2 использует `compose.yaml` по умолчанию (рядом в репозитории сохраняется legacy `docker-compose.yml`). Фактическая сборка и запуск требуют проверки на машине с Docker.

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
