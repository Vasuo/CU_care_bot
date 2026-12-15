-- SQLite schema for the Telegram booking bot.
-- Timestamps are stored as ISO-8601 UTC text.
-- WAL mode and PRAGMA foreign_keys=ON are configured by db/database.py.

CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    messenger_id TEXT NOT NULL UNIQUE,
    time_user_id TEXT,
    role         TEXT NOT NULL CHECK (role IN ('student', 'specialist', 'admin')),
    full_name    TEXT NOT NULL,
    course       INTEGER,
    stream       TEXT,
    active       INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_users_time_user_id
    ON users(time_user_id) WHERE time_user_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS specialists (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL UNIQUE,
    type       TEXT NOT NULL CHECK (type IN ('mentor', 'psychologist')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS slots (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    specialist_id INTEGER NOT NULL,
    start_at     TEXT NOT NULL,
    end_at       TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'free'
                 CHECK (status IN ('free', 'booked', 'closed')),
    created_by   INTEGER,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (end_at > start_at),
    FOREIGN KEY (specialist_id) REFERENCES specialists(id) ON DELETE RESTRICT,
    FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS bookings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id    INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'booked'
               CHECK (status IN ('booked', 'confirmed', 'cancelled', 'no_show', 'completed')),
    comment    TEXT,
    notified   INTEGER NOT NULL DEFAULT 0 CHECK (notified IN (0, 1)),
    reminded_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (slot_id) REFERENCES slots(id) ON DELETE RESTRICT,
    FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS waitlist (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id    INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'waiting'
               CHECK (status IN ('waiting', 'offered', 'accepted', 'expired')),
    offered_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (slot_id) REFERENCES slots(id) ON DELETE RESTRICT,
    FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS admins (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL UNIQUE,
    added_by   INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (added_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS upload_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    filename   TEXT NOT NULL,
    total      INTEGER NOT NULL DEFAULT 0 CHECK (total >= 0),
    added      INTEGER NOT NULL DEFAULT 0 CHECK (added >= 0),
    updated    INTEGER NOT NULL DEFAULT 0 CHECK (updated >= 0),
    errors     INTEGER NOT NULL DEFAULT 0 CHECK (errors >= 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS action_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id   INTEGER,
    action     TEXT NOT NULL,
    entity     TEXT,
    entity_id  INTEGER,
    details    TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS test_results (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id       INTEGER NOT NULL,
    answers          TEXT NOT NULL,
    recommended_type TEXT NOT NULL
                     CHECK (recommended_type IN ('mentor', 'psychologist')),
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Индексы из CONTRACT.md
CREATE INDEX IF NOT EXISTS idx_slots_status_start
    ON slots(status, start_at);
CREATE INDEX IF NOT EXISTS idx_slots_specialist_start
    ON slots(specialist_id, start_at);
CREATE INDEX IF NOT EXISTS idx_bookings_slot_status
    ON bookings(slot_id, status);
CREATE INDEX IF NOT EXISTS idx_bookings_student_status
    ON bookings(student_id, status);
CREATE INDEX IF NOT EXISTS idx_waitlist_slot_status
    ON waitlist(slot_id, status);

-- Один активный элемент очереди (waiting/offered) на пару слот+студент.
-- Защита гонки двойного join: WaitlistService.join ловит IntegrityError и возвращает DUPLICATE.
CREATE UNIQUE INDEX IF NOT EXISTS uq_waitlist_active
    ON waitlist(slot_id, student_id) WHERE status IN ('waiting', 'offered');

-- Time (Mattermost) keeps 26-character user IDs. The rest of the pipeline uses
-- positive integers, so this table assigns each Time ID a stable local integer.
CREATE TABLE IF NOT EXISTS time_ids (
    time_id TEXT PRIMARY KEY,
    seq     INTEGER NOT NULL UNIQUE
);
