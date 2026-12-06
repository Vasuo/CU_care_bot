# C4–C7: подключение корпоративного бота

Выбран вариант B задания: Битрикс24 imbot.v2. Контракт и ограничения —
[corporate_api.md](corporate_api.md). Старый общий HTTP-шлюз описан отдельно
в [CORPORATE_ADAPTER.md](CORPORATE_ADAPTER.md).

## Регистрация на портале

Создать и установить серверное локальное приложение. Для выбранных методов
нужен scope imbot; im и imopenlines добавлять при использовании их методов.
Получить OAuth access/refresh tokens и application_token по процедуре портала.
Обновление access token должно обеспечить окружение приложения.

Вызвать imbot.v2.Bot.register (секрет auth подставляется только локально):

```json
{"auth":"<ACCESS_TOKEN>","fields":{"code":"cu_care_bot","type":"bot","eventMode":"webhook","webhookUrl":"https://bot.example/corp/webhook","properties":{"name":"CU Care"}}}
```

Сохранить result.bot.id в CORP_BOT_ID. Для polling выбрать eventMode=fetch.
Регистрация v2 сама управляет подписками: не дублировать её event.bind.
Затем вызвать imbot.v2.Command.register:

```json
{"auth":"<ACCESS_TOKEN>","botId":42,"fields":{"command":"cu_action","hidden":true,"common":false}}
```

Источники:
[бот](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/bots/bot-register.html),
[команда](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/commands/command-register.html).
Регистрация не выполняется автоматически при старте. Доступов к порталу в этой
сессии нет: это инструкция, а не отчёт о созданном приложении.

## Env и запуск

```dotenv
MESSENGER=corporate
CORP_PROTOCOL=bitrix_bot
CORP_URL=https://portal.example/rest
CORP_TOKEN=<ACCESS_TOKEN>
CORP_BOT_ID=42
CORP_COMMAND=cu_action
CORP_UPDATE_MODE=webhook
CORP_WEBHOOK_TOKEN=<APPLICATION_TOKEN>
CORP_LISTEN_HOST=127.0.0.1
CORP_LISTEN_PORT=8081
DB_PATH=/opt/project/data/corp.db
```

Секреты хранить в /etc/tgbot.env с ограниченными правами, не в Git.
systemd должен иметь EnvironmentFile=/etc/tgbot.env: python сам файл не читает.
Запуск: python app.py. CORP_URL/CORP_TOKEN есть в Settings и модульных алиасах.
Для corporate BOT_TOKEN не требуется. Для Telegram оставить MESSENGER=telegram
и настоящий BOT_TOKEN. Ошибки корпоративных параметров дают понятный лог без
traceback. Отказы API обрабатываются отдельно и не означают успех операции.

Импортировать активных пользователей/роли в отдельную БД с Bitrix messenger_id,
ADMIN_SEED_IDS должны соответствовать этим ID.

## Webhook и проверка

HTTPS reverse proxy направляет /corp/webhook на 127.0.0.1:8081. Токен передаётся
в auth.application_token тела, не в Bearer. Пример для локального стенда:

```sh
curl -i -X POST http://127.0.0.1:8081/corp/webhook \
  --data-urlencode 'event=ONIMBOTV2MESSAGEADD' \
  --data-urlencode 'auth[application_token]=<APPLICATION_TOKEN>' \
  --data-urlencode 'data[bot][id]=42' \
  --data-urlencode 'data[user][id]=123' \
  --data-urlencode 'data[user][bot]=0' \
  --data-urlencode 'data[chat][type]=private' \
  --data-urlencode 'data[chat][dialogId]=123' \
  --data-urlencode 'data[message][id]=789' \
  --data-urlencode 'data[message][authorId]=123' \
  --data-urlencode 'data[message][text]=/start'
```

Ожидается HTTP 200 и меню для активного пользователя. 401 — авторизация,
400 — формат/ID, 503 — заполнена очередь. Успех приёма не доказывает успех
последующего изменения БД.

## Polling и новый адаптер

CORP_UPDATE_MODE=poll, у бота eventMode=fetch. Веб-сервер не запускается.
Offset хранится в памяти; после сбоя возможны повторы и потеря уже принятых,
но ещё не завершённых действий. Устойчивую очередь/ack согласовать до production.

Новый транспорт реализует MessengerAdapter и NormalizedUpdate, подключается
в create_adapter. Если доступен настоящий ID — реализовать send_post, для снятия
кнопок — clear_buttons. SQL и бизнес-логику в адаптер не добавлять.

## Тесты и TODO реального стенда

Запуск только python -B run_tests.py -v. Локальный mock API проверяет нативные
payload/event, auth, кнопки, Да/Нет, ошибки и путь /start → Записаться → Пропустить
→ время → комментарий → Вы записаны с реальными сервисами и временной SQLite.

На портале остаётся: зарегистрировать приложение/бота/команду; проверить версию
API, права, реальные кнопки и edit; пройти запись для всех ролей, сверить БД;
проверить таймаут/рестарт/429/отзыв токена; сохранить обезличенные логи/скриншоты.
После этого согласовать деплой с Васко. Без доступов эти пункты не объявляются
выполненными. tasktracker/amnezia и обновления VPS не затрагиваются.
