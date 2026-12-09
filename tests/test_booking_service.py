"""Unit-тесты BookingService / SlotService на in-memory репозиториях."""
import unittest
from datetime import datetime, timedelta, timezone

from db.database import Database
from db.repo_bookings import RepoBookings
from db.repo_slots import RepoSlots
from services.booking_service import BookingService
from services.results import Codes


class FakeRepoSlots(RepoSlots):
    def __init__(self, db: Database):
        super().__init__(db)
        self._db = db

    def get(self, slot_id):
        return self._db.fetchone("SELECT * FROM slots WHERE id = ?", (slot_id,))

    def try_book(self, slot_id, *, not_before=None):
        # Сервис бронирования идёт через RepoBookings.book_atomic; этот метод
        # оставлен для прямых тестов репозитория и совместимости сигнатуры.
        cur = self._db._conn.execute(
            "UPDATE slots SET status='booked' WHERE id=? AND status='free' "
            "AND (? IS NULL OR julianday(start_at)>julianday(?))",
            (slot_id, not_before, not_before),
        )
        return cur.rowcount == 1

    def release(self, slot_id):
        cur = self._db._conn.execute(
            "UPDATE slots SET status='free' WHERE id=? AND status='booked'", (slot_id,)
        )
        return cur.rowcount == 1

    def close(self, slot_id):
        self._db.execute("UPDATE slots SET status='closed' WHERE id=?", (slot_id,))
        return True


class FakeRepoBookings(RepoBookings):
    def __init__(self, db: Database):
        super().__init__(db)
        self._db = db

    def book_atomic(self, slot_id, student_id, comment=None, *, not_before=None):
        # Реальный RepoBookings.book_atomic открыл бы отдельное соединение к
        # db_path == ':memory:' и увидел пустую БД, поэтому работаем на соединении
        # этого фейка — как остальные переопределённые методы.
        conn = self._db._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            duplicate = conn.execute(
                "SELECT 1 FROM bookings WHERE student_id=? AND slot_id=? "
                "AND status IN ('booked','confirmed') LIMIT 1",
                (student_id, slot_id),
            ).fetchone()
            if duplicate:
                conn.commit()
                return "DUPLICATE", None
            cur = conn.execute(
                "UPDATE slots SET status='booked' WHERE id=? AND status='free' "
                "AND (? IS NULL OR julianday(start_at)>julianday(?))",
                (slot_id, not_before, not_before),
            )
            if cur.rowcount != 1:
                exists = conn.execute("SELECT 1 FROM slots WHERE id=?", (slot_id,)).fetchone()
                conn.commit()
                return ("SLOT_TAKEN" if exists else "NOT_FOUND"), None
            cur = conn.execute(
                "INSERT INTO bookings(slot_id, student_id, comment, status, notified) "
                "VALUES(?,?,?, 'booked', 0)",
                (slot_id, student_id, comment),
            )
            booking_id = cur.lastrowid
            conn.commit()
            return "BOOKED", booking_id
        except Exception:
            conn.rollback()
            raise

    def cancel_active_and_release(self, booking_id):
        from unittest.mock import patch
        # Run the real repository query against this fixture's memory connection.
        with patch("db.repo_bookings.get_connection", return_value=self._db._conn):
            return super().cancel_active_and_release(booking_id)

    def insert(self, **kw):
        cur = self._db._conn.execute(
            "INSERT INTO bookings(slot_id, student_id, comment, status, notified) "
            "VALUES(?,?,?, 'booked', 0)",
            (kw["slot_id"], kw["student_id"], kw.get("comment")),
        )
        return cur.lastrowid

    def get_active_by_student(self, student_id, slot_id):
        return self._db.fetchone(
            "SELECT * FROM bookings WHERE student_id=? AND slot_id=? "
            "AND status IN ('booked','confirmed')",
            (student_id, slot_id),
        )

    def list_active_by_slot(self, slot_id):
        return self._db.fetchall(
            "SELECT * FROM bookings WHERE slot_id=? AND status IN ('booked','confirmed')",
            (slot_id,),
        )

    def list_not_notified(self, student_id):
        return self._db.fetchall(
            "SELECT * FROM bookings WHERE student_id=? AND notified=0", (student_id,)
        )

    def get_by_id(self, booking_id):
        return self._db.fetchone("SELECT * FROM bookings WHERE id=?", (booking_id,))

    def update_status(self, booking_id, status):
        cur = self._db._conn.execute(
            "UPDATE bookings SET status=? WHERE id=?", (status, booking_id)
        )
        return cur.rowcount == 1

    def mark_reminded(self, booking_id, when):
        cur = self._db._conn.execute(
            "UPDATE bookings SET reminded_at=? WHERE id=?",
            (when.isoformat(), booking_id),
        )
        return cur.rowcount == 1

    def list_unconfirmed_before(self, deadline):
        return self._db.fetchall(
            "SELECT * FROM bookings WHERE status='booked' "
            "AND (reminded_at IS NULL OR reminded_at < ?)",
            (deadline.isoformat(),),
        )

    def list_unconfirmed_starting_before(self, cutoff):
        cutoff = cutoff.isoformat() if hasattr(cutoff, "isoformat") else str(cutoff)
        return self._db.fetchall(
            "SELECT b.* FROM bookings b JOIN slots s ON s.id=b.slot_id "
            "WHERE b.status='booked' AND s.start_at <= ? ORDER BY s.start_at, b.id",
            (cutoff,),
        )


def _setup():
    db = Database(":memory:")
    from pathlib import Path
    db.executescript(Path("db/schema.sql").read_text(encoding="utf-8"))
    db.execute("INSERT INTO users(messenger_id, role, full_name) VALUES('1','student','Студент')")
    db.execute("INSERT INTO users(messenger_id, role, full_name) VALUES('2','specialist','Спец')")
    db.execute("INSERT INTO specialists(user_id, type) VALUES(2, 'mentor')")
    start = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=3, hours=1)).isoformat()
    db.execute(
        "INSERT INTO slots(specialist_id, start_at, end_at, status) VALUES(1, ?, ?, 'free')",
        (start, end),
    )
    return db, FakeRepoSlots(db), FakeRepoBookings(db)


class BookingServiceTests(unittest.TestCase):
    def _svc(self, close_before_min=60):
        db, rs, rb = _setup()
        BookingService.init(rs, rb, close_before_min=close_before_min)
        return db, rs, rb

    def test_book_ok(self):
        _, _, _ = self._svc()
        self.assertEqual(BookingService.book(1, 1).code, Codes.BOOKED)

    def test_duplicate(self):
        _, _, _ = self._svc()
        self.assertEqual(BookingService.book(1, 1).code, Codes.BOOKED)
        self.assertEqual(BookingService.book(1, 1).code, Codes.DUPLICATE)

    def test_slot_taken(self):
        db, _, _ = self._svc()
        db.execute("UPDATE slots SET status='booked' WHERE id=1")
        self.assertEqual(BookingService.book(1, 1).code, Codes.SLOT_TAKEN)

    def test_cancel_before_limit(self):
        db, _, _ = self._svc()
        start = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(minutes=90)).isoformat()
        db.execute("UPDATE slots SET start_at=?, end_at=? WHERE id=1", (start, end))
        r = BookingService.book(1, 1)
        bid = r.data["booking_id"]
        self.assertEqual(BookingService.cancel(1, bid).code, Codes.CLOSED)

    def test_cancel_ok(self):
        db, _, _ = self._svc()
        start = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=5, hours=1)).isoformat()
        db.execute("UPDATE slots SET start_at=?, end_at=? WHERE id=1", (start, end))
        r = BookingService.book(1, 1)
        bid = r.data["booking_id"]
        self.assertEqual(BookingService.cancel(1, bid).code, Codes.OK)

    def test_cancel_foreign(self):
        _, _, _ = self._svc()
        r = BookingService.book(1, 1)
        bid = r.data["booking_id"]
        self.assertEqual(BookingService.cancel(999, bid).code, Codes.FORBIDDEN)

    def test_cancel_by_slot_returns_all(self):
        _, _, _ = self._svc()
        r = BookingService.book(1, 1)
        self.assertEqual(r.code, Codes.BOOKED)
        touched = BookingService.cancel_by_slot(1)
        self.assertEqual(touched, [1])

    def test_resend(self):
        _, _, _ = self._svc()
        r = BookingService.book(1, 1)
        bid = r.data["booking_id"]
        self.assertTrue(BookingService.resend_if_not_notified(bid, 1))

    def test_mark_reminded(self):
        db, _, _ = self._svc()
        r = BookingService.book(1, 1)
        bid = r.data["booking_id"]
        self.assertEqual(BookingService.mark_reminded(bid).code, Codes.OK)
        row = db.fetchone("SELECT reminded_at FROM bookings WHERE id=?", (bid,))
        self.assertIsNotNone(row["reminded_at"])

    def test_expire_unconfirmed(self):
        _, _, _ = self._svc()
        BookingService.book(1, 1)
        # Выборка по времени слота: слот фикстуры начинается через 3 дня,
        # поэтому дедлайн должен покрыть его (CONFIRM_WINDOW от «сейчас»).
        deadline = datetime.now(timezone.utc) + timedelta(days=4)
        touched = BookingService.expire_unconfirmed(deadline)
        self.assertEqual(touched, [1])


class SlotServiceCloseTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_cancels_bookings_and_notifies(self):
        db, rs, rb = _setup()
        from services.slot_service import SlotService
        BookingService.init(rs, rb)
        SlotService.init(rs, rb)

        r = BookingService.book(1, 1)
        self.assertEqual(r.code, Codes.BOOKED)

        notified: list[tuple[int, str]] = []
        async def notify(sid, text):
            notified.append((sid, text))
        result = await SlotService.close(1, notify=notify)
        self.assertEqual(result.code, Codes.OK)
        self.assertEqual(result.data["touched"], [1])
        self.assertEqual(len(notified), 1)
        self.assertEqual(notified[0][0], 1)

        row = db.fetchone("SELECT status FROM bookings WHERE slot_id=1 AND student_id=1")
        self.assertEqual(row["status"], "cancelled")
        slot = db.fetchone("SELECT status FROM slots WHERE id=1")
        self.assertEqual(slot["status"], "closed")

    async def test_close_without_bookings(self):
        db, rs, rb = _setup()
        from services.slot_service import SlotService
        SlotService.init(rs, rb)
        async def notify(sid, t):
            pass
        result = await SlotService.close(1, notify=notify)
        self.assertEqual(result.code, Codes.OK)
        self.assertEqual(result.data["touched"], [])

    async def test_close_notifies_offered_waitlist(self):
        db, rs, rb = _setup()
        from db.repo_waitlist import RepoWaitlist
        from services.slot_service import SlotService
        from services.waitlist_service import WaitlistService

        BookingService.init(rs, rb)

        class FakeRepoWaitlist(RepoWaitlist):
            def __init__(self, db_):
                super().__init__(db_)
                self._db = db_

            def list_by_slot_ordered(self, slot_id):
                return self._db.fetchall(
                    "SELECT * FROM waitlist WHERE slot_id=? ORDER BY created_at, id",
                    (slot_id,),
                )

            def update_status(self, entry_id, status):
                cur = self._db._conn.execute(
                    "UPDATE waitlist SET status=? WHERE id=?", (status, entry_id)
                )
                return cur.rowcount == 1

            def list_offered_by_slot(self, slot_id):
                return self._db.fetchall(
                    "SELECT * FROM waitlist WHERE slot_id=? AND status='offered' ORDER BY id",
                    (slot_id,),
                )

        rw = FakeRepoWaitlist(db)
        SlotService.init(rs, rb)
        WaitlistService.init(rs, rw)

        db.execute(
            "INSERT INTO waitlist(slot_id, student_id, status) VALUES(1, 2, 'offered')"
        )

        sent: list[tuple[int, str]] = []
        async def notify(sid, t):
            sent.append((sid, t))
        result = await SlotService.close(1, notify=notify)
        self.assertEqual(result.code, Codes.OK)
        self.assertTrue(any(sid == 2 and "Слот закрыт" in t for sid, t in sent))


if __name__ == "__main__":
    unittest.main()