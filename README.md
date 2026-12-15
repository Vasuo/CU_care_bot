# CU Care Bot — запись к специалистам в корпоративном мессенджере Time

Бот для записи студентов и сотрудников к психологам и наставникам: расписание специалиста, запись на свободный слот, очередь ожидания, отмена, напоминания, отчёты для администраторов.

Работает внутри корпоративного мессенджера Time (совместим с Mattermost API v4). Транспорт изолирован: бизнес-логика (`core/`, `services/`) не знает о мессенджере, общение идёт через слой `messenger/`. Есть второй транспорт — Telegram (`MESSENGER=telegram`), он используется только для демо и локальной разработки.

---

## 1. Возможности и сценарии

### Роли

| Роль | Что может |
|---|---|
| Студент (`student`) | записаться на слот, смотреть свои записи, отменять, вставать в очередь, проходить опрос |
| Специалист (`specialist`) | создавать, изменять, удалять свои слоты; видеть записи к себе |
| Администратор (`admin`) | создавать слоты за любого специалиста, отчёты, список администраторов, импорт списка людей из CSV |

Роль хранится в БД. Меню строится по роли при каждом `/start` (или при сообщении `меню`).

### Запись на приём (студент)

`Записаться` → опрос (можно `Пропустить`) → фильтры (специалист, тип, даты) → `Показать время` → выбор слота → комментарий или `Без комментария` → «Вы записаны».

### Мои записи и отмена

`Мои записи` → карточка с датой, специалистом, статусом → `Отменить` (с подтверждением). Освободившийся слот снова становится доступным.

### Очередь ожидания

Если свободных слотов нет — `Очередь` → встать в очередь (позиция видна), выйти из очереди. Позиции пересчитываются автоматически.

### Работа специалиста

`Мои слоты` → список слотов (будущие сверху) → создать одиночный слот, создать серию (мастер: даты, часы, длительность, дни недели), изменить, удалить. Удаление занятого слота требует подтверждения.

### Админка

- `Создать слоты` — массовое создание слотов за любого специалиста (мастер с предпросмотром).
- `Отчёты` — 4 типа: посещаемость, загрузка слотов, длина очереди, отмены. Период задаётся текстом `ГГГГ-ММ-ДД ГГГГ-ММ-ДД`; результат — сводка в чате плюс CSV-файл вложением.
- `Админы` — список администраторов.
- `Загрузить списки` — импорт CSV с людьми (см. раздел 2).

### Автоматика (планировщик)

- напоминание накануне приёма;
- закрытие слота за час до начала (новые записи запрещаются);
- таймаут оффера очереди 30 минут, затем оффер уходит следующему;
- ежедневная уборка просроченных офферов.

---

## 2. Импорт списка людей (CSV) — читать внимательно

### Формат файла

```
full_name,course,stream,role,messenger_id,login,specialist_type
```

| Колонка | Обязательна | Что это |
|---|---|---|
| `full_name` | да | ФИО, как показывать в боте |
| `course` | нет | курс (число) |
| `stream` | нет | поток |
| `role` | да | `student`, `specialist` или `admin` |
| `messenger_id` | нет | внутренний числовой ID. Оставьте пустым — бот посчитает сам |
| `login` | фактически да | логин в Time без `@`. По нему бот находит человека |
| `specialist_type` | для специалистов | `psychologist` или `mentor` |

Пример:

```
full_name,course,stream,role,messenger_id,login,specialist_type
Иван Калинин,1,1,student,,i.kalinin,
Кирилл Москалев,1,1,specialist,,k.moskalev,psychologist
Пётр Админов,,,admin,,p.adminov,
```

### Главное предупреждение

**Импорт работает как полный снимок списка.** Все, кого нет в файле, деактивируются и теряют доступ к боту.

Поэтому:

1. Всегда включайте в файл действующих администраторов, включая себя. Загрузили файл без себя — потеряли админку.
2. Перед загрузкой сверьте текущий состав: кнопка `Админы` показывает администраторов, кнопка `Скачать CSV-шаблон` даёт только заголовки.
3. Если доступ всё же потерян, восстановить может только человек с SSH:

```sh
cd /opt/project && venv/bin/python -c "
import sqlite3; c=sqlite3.connect('data/time.db')
c.execute('UPDATE users SET active=1'); c.commit(); print('ok')"
systemctl restart tgbot
```

Деактивация не удаляет записи и слоты — только закрывает доступ к боту.

### Что происходит после импорта

Бот по каждой строке обращается в Time, находит человека по `login`, записывает исходный Time ID и начинает видеть его сообщения без перезапуска: список для приёма сообщений читается из БД примерно раз в 20 секунд. Никаких правок конфигурации не требуется.

---

## 3. Развёртывание на сервере с нуля

Требуется: Ubuntu 22.04 или 24.04, домен либо поддомен, указывающий на сервер, токен бота в Time, минимум 1 ГБ RAM (комфортно 2 ГБ).

### 3.1. Подготовка системы

```sh
apt update && apt install -y python3-venv python3-pip curl git ufw
ufw allow OpenSSH && ufw allow 80,443/tcp && ufw --force enable

# при 1 ГБ RAM — swap
fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

### 3.2. Код

```sh
git clone <URL-репозитория> /opt/project
cd /opt/project
python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
venv/bin/python -B run_tests.py
```

Последняя команда должна завершиться словом `OK`.

### 3.3. Данные бота в Time

Запросите у администратора Time:

1. Токен бота. Проверка:

```sh
curl -sS -H "Authorization: Bearer <ТОКЕН>" https://<адрес-Time>/api/v4/users/me
```

2. ID бота — поле `id` из ответа выше.

Бот должен быть добавлен в команду, где будут работать пользователи.

### 3.4. Публичный адрес для кнопок

Кнопки в Time работают как HTTP-запрос на ваш сервер, поэтому нужен публичный адрес с валидным сертификатом. Вариант без покупки домена — `sslip.io`: имя вида `91-198-220-185.sslip.io` автоматически указывает на IP.

```sh
apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
  | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt \
  > /etc/apt/sources.list.d/caddy-stable.list
apt update && apt install -y caddy

cat > /etc/caddy/Caddyfile <<'EOF'
<ВАШ-ДОМЕН> {
    handle /time/action {
        reverse_proxy 127.0.0.1:8081
    }
    respond "CU Care bot" 200
}
EOF
systemctl reload caddy
```

Проверка: до запуска бота ответ `502`, после запуска `400`.

```sh
curl -o /dev/null -w '%{http_code}\n' https://<ВАШ-ДОМЕН>/time/action
```

### 3.5. Конфигурация

```sh
cat > /etc/tgbot.env <<'EOF'
MESSENGER=corporate
CORP_PROTOCOL=time
CORP_URL=https://<адрес-Time>
CORP_TOKEN=<токен бота>
CORP_UPDATE_MODE=ws
CORP_WEBHOOK_TOKEN=<openssl rand -hex 32>
TIME_ACTION_URL=https://<ВАШ-ДОМЕН>/time/action
TIME_BOT_USER_ID=<ID бота>
CORP_LISTEN_HOST=127.0.0.1
CORP_LISTEN_PORT=8081
DB_PATH=/opt/project/data/time.db
TZ=Europe/Moscow
CONFIRM_REQUIRED=0
LOG_LEVEL=INFO
EOF
chmod 600 /etc/tgbot.env
mkdir -p /opt/project/data
```

| Переменная | Назначение |
|---|---|
| `CORP_TOKEN` | токен бота в Time |
| `CORP_WEBHOOK_TOKEN` | секрет, который Time передаёт при нажатии кнопки |
| `TIME_ACTION_URL` | публичный адрес приёма нажатий, тот же путь, что в Caddy |
| `TIME_BOT_USER_ID` | ID бота в Time |
| `CONFIRM_REQUIRED=0` | подтверждение записи не требуется (рекомендуется) |
| `TIME_POLL_USERS` | не нужна: список людей берётся из БД. Оставлена как аварийный режим — если задана, заменяет список из БД |

### 3.6. Первый администратор

Сразу после установки БД пуста, поэтому работать может только тот, кого вы добавите этой командой:

```sh
cd /opt/project
set -a; . /etc/tgbot.env; set +a
venv/bin/python -m scripts.bootstrap_admin <ваш-логин-в-Time> "<Ваше ФИО>"
```

Пример:

```sh
venv/bin/python -m scripts.bootstrap_admin p.adminov "Пётр Админов"
```

Команда создаёт пользователя с ролью `admin`, при необходимости создаёт схему БД и записывает Time ID. Повторный запуск безопасен — запись обновится.

Роль можно указать третьим аргументом: `admin`, `specialist` или `student`.

### 3.7. Служба

```sh
cat > /etc/systemd/system/tgbot.service <<'EOF'
[Unit]
Description=CU Care Bot (Time)
After=network.target

[Service]
WorkingDirectory=/opt/project
ExecStart=/opt/project/venv/bin/python app.py
EnvironmentFile=/etc/tgbot.env
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now tgbot
sleep 12
journalctl -u tgbot -n 20 --no-pager
```

Ожидается: `scheduler started`, `corporate adapter started`, `Time poll: N users configured (source=db)`, без `Traceback`.

### 3.8. Первый вход и загрузка остальных

1. Откройте чат с ботом в Time (поиск по имени бота) и отправьте `меню`. Если клиент пишет «Couldn't find the command /start» — нажмите «Click here to send as a message».
2. Должно прийти админское меню.
3. `Загрузить списки` → приложите CSV со всеми людьми, включая себя.
4. Ожидайте ответ «добавлено N, обновлено M, ошибок 0».
5. Через 20 секунд бот начнёт видеть новых людей, перезапуск не нужен.

Проверка, что список подхватился:

```sh
journalctl -u tgbot --since "3 min ago" --no-pager | grep "Time poll"
```

Должна появиться строка `Time poll: refreshed -> N users`.

### 3.9. Эксплуатация

```sh
systemctl status tgbot
systemctl restart tgbot
journalctl -u tgbot -f

# проверка кнопочного эндпоинта, 400 означает что сервер жив
curl -o /dev/null -w '%{http_code}\n' https://<ВАШ-ДОМЕН>/time/action

# состояние БД
cd /opt/project && venv/bin/python -c "
import sqlite3; c=sqlite3.connect('data/time.db')
print('users', c.execute('select count(*) from users where active=1').fetchone()[0])
print('free slots', c.execute(\"select count(*) from slots where status='free'\").fetchone()[0])
print('bookings', c.execute('select count(*) from bookings').fetchone()[0])"
```

Резервная копия — файл `data/time.db`. Копировать при остановленной службе либо вместе с файлами `-wal` и `-shm`, либо использовать `scripts/backup_db.py`.

---

## 4. Известные ограничения

| Что | Подробности |
|---|---|
| Приём сообщений опросом | В части установок Time не присылает боту события о новых сообщениях. Бот опрашивает каналы раз в 2 секунды, поэтому задержка ответа до 2 секунд |
| Кнопки и перезапуск | Кнопки привязаны к сессии процесса. После рестарта нажатие старой кнопки возвращает свежее меню, действие не выполняется |
| `/start` | Бот не может регистрировать слэш-команды. Отправляйте `/start` через «Click here to send as a message» либо просто пишите `меню` |
| Состояние диалога в памяти | Рестарт во время заполнения формы прерывает её |
| Очередь | Встать в очередь и видеть позицию можно. Автоматическая выдача освободившегося места по кнопке не реализована |
| Посещаемость | Статусы «пришёл» и «не пришёл» вручную не выставляются, отчёт посещаемости показывает 0 |
| Импорт CSV | Полная замена списка: отсутствующих в файле деактивирует. Всегда включайте администраторов |
| Один вуз, один процесс | Мультиарендность не поддерживается |

---

## 5. Разработка

```sh
python -B run_tests.py        # полный набор
python -B run_tests.py -v     # подробно
```

Слои: `handlers` → `services` → репозитории SQLite; `messenger/` — транспорт. `core/` и `services/` не импортируют `messenger/`.

Скрипты `scripts/seed_demo.py` и `scripts/seed_time_demo.py` — демонстрационные данные. Для эксплуатации не используются, оставлены как артефакт для локальных проверок.