# Подключение бота к корпоративному мессенджеру Time (`time-messenger.ru`)

Мессенджер **Time** (Т-Банк, архитектура на базе Mattermost) поддерживается нативно через `CORP_PROTOCOL=time` (`messenger/time_adapter.py`).

Документация платформы: https://time-messenger.ru/documentation/ (API v4).

## 1. Создание бота в Time

1. В пространстве Time откройте **Интеграции → Учетные записи ботов** и создайте нового бота.
2. Выпустите токен доступа бота — это значение `CORP_TOKEN`.
3. Убедитесь, что у бота есть права на создание DM-каналов (`create_direct_channel`), отправку/редактирование сообщений и работу с файлами.
4. Сервер Time должен иметь сетевой доступ к HTTP(S)-эндпоинту бота (`TIME_ACTION_URL`, например `https://bot.example.ru/time/action`) для доставки нажатий на интерактивные кнопки. Для входящих личных сообщений используется исходящее WebSocket-соединение бота к серверу Time (`/api/v4/websocket`).

## 2. Переменные окружения

```dotenv
MESSENGER=corporate
CORP_PROTOCOL=time
CORP_URL=https://time.example.ru
CORP_TOKEN=<TIME_BOT_TOKEN>
CORP_UPDATE_MODE=ws
CORP_WEBHOOK_TOKEN=<RANDOM_ACTION_SECRET>
CORP_LISTEN_HOST=127.0.0.1
CORP_LISTEN_PORT=8081
TIME_ACTION_URL=https://bot.example.ru/time/action
# Опционально (если не указан — определяется через GET /api/v4/users/me):
TIME_BOT_USER_ID=
DB_PATH=/opt/project/data/time.db
```

- Секреты хранить в `/etc/tgbot.env`, не в Git.
- `BOT_TOKEN` в режиме `MESSENGER=corporate` не обязателен.
- Reverse proxy (nginx/caddy) направляет `POST /time/action` на `127.0.0.1:8081`.

## 3. Используемые методы Time API v4

| Операция | Метод и путь | Назначение |
| --- | --- | --- |
| Профиль бота | `GET /api/v4/users/me` | Получение `bot_user_id`, если не задан `TIME_BOT_USER_ID` |
| Личный чат (DM) | `POST /api/v4/channels/direct` | Получение `channel_id` пары `[bot_user_id, target_user_id]` |
| Отправка сообщения и кнопок | `POST /api/v4/posts` | Сообщение + `props.attachments[].actions[]` |
| Редактирование и снятие кнопок | `PUT /api/v4/posts/{post_id}/patch` | Изменение текста/кнопок и очистка `attachments: []` |
| Загрузка файла (CSV-отчёт) | `POST /api/v4/files` | Загрузка файла в DM-канал + отправка поста с `file_ids` |
| Скачивание файла | `GET /api/v4/files/{file_id}` | Получение содержимого загруженного файла |
| Входящие личные сообщения | `WSS /api/v4/websocket` | `authentication_challenge` → события `posted` (`channel_type == "D"`) |
| Нажатия кнопок | `POST /time/action` (на бот) | `PostActionIntegrationRequest` → ответ `PostActionIntegrationResponse` |

## 4. Строковые `user_id` Time и `messenger_id` в БД

В Time `user_id` — 26-символьная строка, тогда как `db/repo_users.py` и `aiogram` ожидают положительный `int`.

- `TimeAdapter` использует детерминированную функцию `time_user_id_to_int(raw_id)` (`messenger/time_adapter.py`):
  - если `raw_id` уже положительное число (например, `"5232862031"`), возвращается `int(raw_id)`;
  - для строкового Time ID вычисляется устойчивый 53-битный положительный `int` (одинаковый между перезапусками).
- Для первичной загрузки пользователей в `users.messenger_id` и `ADMIN_SEED_IDS` используйте значение `time_user_id_to_int("<time_user_id>")` (либо прямой числовой ID, если шлюз/сид использует числа).

## 5. Ограничения и проверка на живом стенде

- Поддерживаются только личные чаты (`channel_type == "D"`); сообщения из публичных/приватных каналов игнорируются.
- Карта тикетов кнопок и локальных `message_id` хранится в памяти (до 4096 записей): после рестарта старые кнопки возвращают `ephemeral_text` «Кнопка устарела. Откройте меню заново.».
- Автотесты (`tests/test_time_adapter.py`) проверяют полный цикл на локальном `aiohttp`-сервере (WebSocket + REST + `/time/action` + SQLite). Живой smoke на реальном инстансе Time нужно пройти отдельно после получения `CORP_URL`, `CORP_TOKEN` и настройки `TIME_ACTION_URL`.
