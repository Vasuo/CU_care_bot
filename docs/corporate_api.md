# C1: вариант B — личный чат-бот Битрикс24 imbot.v2

Выбран вариант B подробного задания Льва. Open Channels и 1С одновременно
не реализуются. Сведения о Time не используются. Старый общий шлюз остаётся
в режиме CORP_PROTOCOL=gateway; нативный режим — bitrix_bot.

| Операция | Метод |
| --- | --- |
| Отправка | imbot.v2.Chat.Message.send |
| Изменение и снятие кнопок | imbot.v2.Chat.Message.update |
| Polling | imbot.v2.Event.get |
| Настройка бота | imbot.v2.Bot.register |
| Команда кнопок | imbot.v2.Command.register |

Авторизация реализации: CORP_TOKEN — OAuth access token в поле auth,
CORP_URL — REST-base, например https://portal.example/rest. Для REST-webhook
допускается приватный REST-base с дополнительным CORP_BOT_TOKEN; такой URL
также секретный. Автоматического refresh OAuth нет: токен обновляет окружение.
Обязательный botId задаётся CORP_BOT_ID.

Пример отправки (placeholder заменить только локально, не публиковать секрет):

```sh
curl -sS -X POST "$CORP_URL/imbot.v2.Chat.Message.send" \
  -H 'Content-Type: application/json' \
  -d '{"auth":"<ACCESS_TOKEN>","botId":42,"dialogId":"123","fields":{"message":"Проверка"}}'
```

Ответ: `{"result":{"id":789}}`. Изменение — POST
`CORP_URL/imbot.v2.Chat.Message.update`:

```json
{"auth":"<ACCESS_TOKEN>","botId":42,"messageId":789,"fields":{"message":"Исправлено"}}
```

Ответ: `{"result":{"result":true}}`. Вызовы с ошибкой API/HTTP возвращают False.
Сеть повторяется один раз по C2; при потерянном ответе send возможен дубль.
Не включайте shell tracing и не сохраняйте настоящие auth в истории команд.

## Входящие события

Webhook POST /corp/webhook принимает форму PHP-вида data[bot][id] и т.п.,
проверяет auth.application_token верхнего уровня по CORP_WEBHOOK_TOKEN.
JSON той же структуры поддержан для тестирования. Проверяются бот, пользователь,
личный dialogId, автор; неизвестные события/группы игнорируются.
Обрабатываются MESSAGEADD, COMMANDADD и JOINCHAT семейства ONIMBOTV2.

Кнопки — зарегистрированная команда cu_action, COMMAND_PARAMS — случайный ticket.
В памяти ticket связан с messenger_id, действием и реальным ID исходящего
сообщения. Контекст события должен быть keyboard; ручной вызов не считается
нажатием. Внутренние users.id не используются как messenger_id.

Polling: eventMode=fetch у бота. Запрос Event.get содержит offset и limit=100;
ответ — result.events и nextOffset. Следующий вызов подтверждает предыдущий
пакет. Неверный пакет не продвигает offset. Подтверждение означает приём в память,
а не долговременное завершение бизнес-операции.

## Ограничения

Текст ограничен 20 000 символами; REST-лимиты зависят от портала/тарифа.
429 не повторяется вслепую; лимиты и Retry-After проверить на стенде.
Локальная очередь — 256 событий; tickets/владельцы сообщений и webhook-дедуп
ограничены 4096 записями. После рестарта старые кнопки недействительны,
редактирование неизвестных ID отклоняется. Нужна отдельная корпоративная БД
с ID сотрудников Битрикс24; Telegram ID нельзя автоматически переносить.
Нет гарантии exactly-once. Группы, Open Channels, файлы и refresh OAuth не
входят в этот вариант. Нет серверной идемпотентности повтора send.

## Официальные источники

- [Отправка](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/messages/chat-message-send.html)
- [Изменение](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/messages/chat-message-update.html)
- [События](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/events/events.html)
- [Polling](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/events/event-get.html)
- [Клавиатуры](https://apidocs.bitrix24.ru/api-reference/chat-bots/chat-bots-v2/imbot.v2/messages/message-keyboards.html)
