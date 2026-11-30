import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from db.repo_bookings import RepoBookings
from db.database import get_connection, connection


class BookingAtomicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.sqlite3")

        conn = sqlite3.connect(self.db_path)
        conn.executescript(
            Path("db/schema.sql").read_text(encoding="utf-8")
        )
        conn.execute(
            "INSERT INTO users(messenger_id, role, full_name) VALUES('100', 'student', 'Student 1')"
        )
        conn.execute(
            "INSERT INTO users(messenger_id, role, full_name) VALUES('101', 'student', 'Student 2')"
        )
        conn.execute(
            "INSERT INTO users(messenger_id, role, full_name) VALUES('200', 'specialist', 'Specialist')"
        )
        conn.execute(
            "INSERT INTO specialists(user_id, type) VALUES(3, 'mentor')"
        )
        conn.execute("""
            INSERT INTO slots(specialist_id, start_at, end_at, status)
            VALUES(1, '2027-01-01T10:00:00Z',
                      '2027-01-01T11:00:00Z', 'free')
        """)
        conn.commit()
        conn.close()

        # Один раз включаем WAL до запуска параллельных потоков.
        wal_conn = get_connection(self.db_path)
        wal_conn.close()

        self.repo = RepoBookings(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_successful_booking(self):
        status, booking_id = self.repo.book_atomic(1, 1)

        self.assertEqual(status, "BOOKED")
        self.assertIsNotNone(booking_id)

        with connection(self.db_path) as conn:
            slot = conn.execute(
                "SELECT status FROM slots WHERE id=1"
            ).fetchone()
            booking = conn.execute(
                "SELECT * FROM bookings WHERE id=?", (booking_id,)
            ).fetchone()

        self.assertEqual(slot["status"], "booked")
        self.assertIsNotNone(booking)

    def test_insert_failure_rolls_back_slot(self):
        with connection(self.db_path) as conn:
            conn.execute("""
                CREATE TRIGGER fail_booking_insert
                BEFORE INSERT ON bookings
                BEGIN
                    SELECT RAISE(ABORT, 'forced insert failure');
                END
            """)

        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.book_atomic(1, 1)

        with connection(self.db_path) as conn:
            slot = conn.execute(
                "SELECT status FROM slots WHERE id=1"
            ).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) FROM bookings"
            ).fetchone()[0]

        self.assertEqual(slot["status"], "free")
        self.assertEqual(count, 0)

    def test_two_concurrent_bookings_only_one_succeeds(self):
        barrier = threading.Barrier(2)

        def book(student_id):
            barrier.wait()
            return self.repo.book_atomic(1, student_id)[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(book, 1),
                pool.submit(book, 2),
            ]
            results = [f.result(timeout=40) for f in futures]

        self.assertCountEqual(results, ["BOOKED", "SLOT_TAKEN"])

        with connection(self.db_path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE slot_id=1"
            ).fetchone()[0]

        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
