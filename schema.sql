
-- =====================================================
-- Telegram Booking Bot
-- SQLite Database Schema
-- =====================================================

-- 1. USERS
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    messenger_id TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL
        CHECK (role IN ('student', 'specialist', 'admin')),
    full_name TEXT NOT NULL,
    course INTEGER,
    stream TEXT,
    active INTEGER NOT NULL DEFAULT 1
        CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);


-- 2. SPECIALISTS
CREATE TABLE IF NOT EXISTS specialists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    type TEXT NOT NULL
        CHECK (type IN ('mentor', 'psychologist')),
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE
);


-- 3. SLOTS
CREATE TABLE IF NOT EXISTS slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    specialist_id INTEGER NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'free'
        CHECK (status IN ('free', 'booked', 'closed')),
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    CHECK (end_at > start_at),

    FOREIGN KEY (specialist_id)
        REFERENCES specialists(id)
        ON DELETE RESTRICT,

    FOREIGN KEY (created_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- 4. BOOKINGS
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked'
        CHECK (status IN (
            'booked',
            'confirmed',
            'cancelled',
            'no_show',
            'completed'
        )),
    comment TEXT,
    notified INTEGER NOT NULL DEFAULT 0
        CHECK (notified IN (0, 1)),
    reminded_at TEXT,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    FOREIGN KEY (slot_id)
        REFERENCES slots(id)
        ON DELETE RESTRICT,

    FOREIGN KEY (student_id)
        REFERENCES users(id)
        ON DELETE RESTRICT
);


-- 5. WAITLIST
CREATE TABLE IF NOT EXISTS waitlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN (
            'waiting',
            'offered',
            'accepted',
            'expired'
        )),
    offered_at TEXT,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    FOREIGN KEY (slot_id)
        REFERENCES slots(id)
        ON DELETE RESTRICT,

    FOREIGN KEY (student_id)
        REFERENCES users(id)
        ON DELETE RESTRICT
);


-- 6. ADMINS
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    added_by INTEGER,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    FOREIGN KEY (added_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- 7. UPLOAD_LOG
CREATE TABLE IF NOT EXISTS upload_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0
        CHECK (total >= 0),
    added INTEGER NOT NULL DEFAULT 0
        CHECK (added >= 0),
    updated INTEGER NOT NULL DEFAULT 0
        CHECK (updated >= 0),
    errors INTEGER NOT NULL DEFAULT 0
        CHECK (errors >= 0),
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);


-- 8. ACTION_LOG
CREATE TABLE IF NOT EXISTS action_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER,
    action TEXT NOT NULL,
    entity TEXT,
    entity_id INTEGER,
    details TEXT,
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    FOREIGN KEY (actor_id)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- 9. TEST_RESULTS
CREATE TABLE IF NOT EXISTS test_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    answers TEXT NOT NULL
        CHECK (
            json_valid(answers)
            AND json_type(answers) = 'object'
        ),
    recommended_type TEXT NOT NULL
        CHECK (recommended_type IN ('mentor', 'psychologist')),
    created_at TEXT NOT NULL DEFAULT
        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),

    FOREIGN KEY (student_id)
        REFERENCES users(id)
        ON DELETE CASCADE
);
