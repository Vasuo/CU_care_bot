# Smoke-отчёт и проверка готовности (v1)

Дата проверки: 2026-12-09
Ветка: `codex/vova-corp-verify` (от `origin/main` `d6ed152`, после мержа PR #15 со scheduler).

---

## 1. Базовый прогон и CI (Задача 2.1)

| Проверка | Статус | Комментарий |
| --- | --- | --- |
| `python -B run_tests.py -v` | **OK** | 194 теста OK (150s), 0 ошибок и падений. |
| GitHub Actions `Tests` на `main` | **OK** | Последний workflow run `48335872215` (`Merge pull request #15`) — `completed / success` (41s). |

---

## 2. Покрытие автотестами и честные ограничения (Задача 2.2)

Покрыто автотестами без внешней сети:
- `tests/test_corporate_http.py` — локальный `aiohttp`-сервер: `send`, `edit`, 503, `ok:false`, webhook (401/400/200/503), дедупликация `event_id`, переполнение очереди, `ask_confirm` Yes/No/таймаут/чужой пользователь/close, polling.
- `tests/test_bitrix_adapter.py` — нативный протокол Битрикс24 `imbot.v2` (webhook/polling, клавиатуры, `ask_confirm`, E2E-запись на реальном SQLite).
- `tests/test_final_integration.py`, `tests/test_integration_booking.py`, `tests/test_real_ports.py`, `tests/test_ux.py`, `tests/test_ui_navigation.py` — `Dispatcher` + реальные порты + временный SQLite.
- `tests/test_scheduler_service.py` — 5 реальных задач scheduler и идемпотентность.

**НЕ покрыто (зафиксировано честно):**
1. Реальный стенд Битрикс24, 1С или Time (`time-messenger.ru`): регистрация приложения/бота, scope, токены, права, сетевые лимиты.
2. Реальные ID исходящих сообщений в режиме `CORP_PROTOCOL=gateway`: `send_message` возвращает `bool`, настоящий `message_id` контрактом шлюза не отдаётся (в `bitrix_bot` реальный ID возвращается через `send_post`).
3. Отправка и загрузка файлов (CSV-отчёты и импорт списков) в корпоративном режиме не поддерживаются — только Telegram.
4. Групповые чаты не поддерживаются — только личные чаты (DM).

---

## 3. Локальный smoke корпоративного режима (Задача 2.3)

| Проверка | Статус | Комментарий |
| --- | --- | --- |
| `scripts/corp_mock.py` + `app.py` (`MESSENGER=corporate`, `CORP_UPDATE_MODE=poll`, временная SQLite после `scripts/seed_demo.py`) | **OK** | В логе `app.py` есть `scheduler started (tasks=5)` и `corporate adapter started` без `Traceback`. `corp_mock` отдал `{"user_id": 5232862031, "text": "/start"}` и получил `POST /api/messages/send` с `user_id=5232862031` (`messenger_id`, не внутренний `users.id=1`) и текстом меню `Выберите действие:`. |
| Проверка лога `corporate adapter started` | **OK (исправлено)** | `bot/corporate_runtime.py` писал только в `bot.corporate_runtime`, не подключённый к handler `cunitar`; добавлена запись в `cunitar.corporate` с сохранением прежнего логгера для тестов. |
| Проверка риска `SlotService.close` / `WaitlistService.notify_offered` (`users.id` vs `messenger_id`) | **OK (проверено в коде)** | В `services/scheduler_service.py` (PR #15) вызов `SlotService.close` уже обёрнут в `_close_notify(deps)`, который конвертирует `student_id -> messenger_id` через `repo_users.get_by_id`. При этом прямой вызов `SlotService.close(..., notify=adapter.send_message)` без обёртки по-прежнему передаст внутренний `users.id` — это контрактное ограничение, которое нужно учитывать при новых вызовах. |

---

## 4. Docker-конфигурация (Задача 2.4)

| Проверка | Статус | Комментарий |
| --- | --- | --- |
| `Dockerfile`: пользователь `bot` (uid `10001`), не root | **OK (статически)** | `groupadd --gid 10001 bot && useradd --uid 10001 ...`, `USER bot`. |
| `compose.yaml`: `DB_PATH=/app/data/bot.db`, том `bot_data`, `env_file: .env`, профиль `demo` | **OK (статически)** | Проверено в `compose.yaml`. Рядом в репозитории сохраняется legacy `docker-compose.yml` (Compose v2 по умолчанию выбирает `compose.yaml`). |
| `.dockerignore`: исключены `.env`, `*.db`, `tests/`, `docs/` | **OK (исправлено)** | В `.dockerignore` добавлены `tests/` и `docs/`; `.env` и `*.db` уже были исключены. |
| Живой прогон `docker compose build` / `seed_demo` / `up -d` / `down` / `down -v` | **NOT RUN** | Docker не установлен на локальной машине проверки; прогон нужен на хосте с Docker Engine. |

---

## 5. Чеклист сквозных сценариев Telegram (Задача 2.6)

> Живой Telegram-стенд (`BOT_TOKEN` и тестовый чат) в текущей сессии недоступен, поэтому ручной прогон в Telegram отмечен честно как `NOT RUN`. Рядом указано покрытие автотестами на `Dispatcher` + реальные порты + SQLite.

| # | Сценарий | Ручной Telegram | Автотесты (SQLite + Dispatcher) | Комментарий |
| --- | --- | --- | --- | --- |
| 1 | `/start` под каждой ролью → правильное меню | **NOT RUN** | **OK** (`test_week1.py`, `test_real_ports.py`) | Нужен ручной проход под студентом, психологом и админом в Telegram. |
| 2 | Студент: Записаться → фильтры (только психолог) → выбор слота → комментарий → бронь → Мои записи → отмена | **NOT RUN** | **OK** (`test_integration_booking.py`, `test_real_ports.py`, `test_ux.py`) | В v1 наставники отключены, тест-опрос — заглушка с пропуском. |
| 3 | Очередь: встать на занятый слот → позиция → выход | **NOT RUN** | **OK** (`test_integration_booking.py`, `test_real_ports.py`) | Позиция вычисляется, выход и оффер проверены на SQLite. |
| 4 | Специалист: создать слот → редактировать → удалить с подтверждением | **NOT RUN** | **OK** (`test_staff_workflows.py`, `test_ui_navigation.py`) | Подтверждение удаления с токеном проверено. |
| 5 | Админ: импорт CSV (нормальный, ошибочный, пустой), bulk-создание слотов, все 4 отчёта с CSV-файлом, `/admins` | **NOT RUN** | **OK** (`test_final_integration.py`, `test_staff_workflows.py`, `test_real_ports.py`) | Проверено с реальными `ListService` и `ReportService`. |
| 6 | Двойной тап по кнопке брони → одна бронь | **NOT RUN** | **OK** (`test_week1.py`, `test_week3_stress_race.py`) | Защита `ActionMiddleware` + атомарная транзакция в `BookingService.book`. |
| 7 | Рестарт процесса в середине сценария → «сессия прервана» | **NOT RUN** | **OK** (`test_week1.py`, `test_real_ports.py`, `test_ui_navigation.py`) | Проверено для текстовых сообщений и устаревших callback-кнопок. |
