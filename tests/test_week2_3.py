import csv
import functools
import json
import tempfile
import unittest
from pathlib import Path

from db.database import init_db, connection as get_connection
from db.repo_users import RepoUsers
from db.repo_specialists import SpecialistRepository
from db.repo_logs import RepoLogs
from db.repo_bookings import RepoBookings
from db.repo_waitlist import RepoWaitlist
from core.lists import ListService, InvalidCSVError
from core.reports import ReportService


class WeekTwoThreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = str(self.root / "test.sqlite3")
        init_db(self.db)
        self.users = RepoUsers(self.db)
        self.specialists = SpecialistRepository(self.db)
        self.logs = RepoLogs(self.db)
        self.student_id = self.users.create("10001", "student", "Студент")
        self.student2_id = self.users.create("10002", "student", "Студент 2")
        self.specialist_user_id = self.users.create("20002", "specialist", "Анна Специалист")
        with get_connection(self.db) as conn:
            self.specialist_id = conn.execute(
                "INSERT INTO specialists(user_id,type) VALUES(?, 'mentor')",
                (self.specialist_user_id,),
            ).lastrowid
            self.slot1 = conn.execute(
                "INSERT INTO slots(specialist_id,start_at,end_at,status) "
                "VALUES(?,?,?,'booked')",
                (self.specialist_id, "2030-01-12T10:00:00Z", "2030-01-12T10:30:00Z"),
            ).lastrowid
            self.slot2 = conn.execute(
                "INSERT INTO slots(specialist_id,start_at,end_at,status) "
                "VALUES(?,?,?,'free')",
                (self.specialist_id, "2030-01-12T11:00:00Z", "2030-01-12T11:30:00Z"),
            ).lastrowid
            conn.execute(
                "INSERT INTO bookings(slot_id,student_id,status) VALUES(?,?,'completed')",
                (self.slot1, self.student_id),
            )
            conn.execute(
                "INSERT INTO bookings(slot_id,student_id,status) VALUES(?,?,'no_show')",
                (self.slot1, self.student_id),
            )
            conn.execute(
                "INSERT INTO waitlist(slot_id,student_id,status) VALUES(?,?,'waiting')",
                (self.slot1, self.student_id),
            )
            conn.execute(
                "INSERT INTO waitlist(slot_id,student_id,status) VALUES(?,?,'waiting')",
                (self.slot1, self.student2_id),
            )

    def tearDown(self):
        import gc, time
        gc.collect(); time.sleep(0.05)
        self.tmp.cleanup()

    def test_week2_csv_import_masking_and_rotation(self):
        uploads = self.root / "uploads"
        service = ListService(self.users, self.specialists, self.logs, uploads,
                              conn_factory=functools.partial(get_connection, self.db))
        for i in range(4):
            source = self.root / f"users{i}.csv"
            source.write_text(
                "full_name,course,stream,role,messenger_id\n"
                f"Новый {i},1,A,student,3000{i}\n",
                encoding="utf-8",
            )
            parsed = service.parse(source)
            result = service.apply(parsed)
            self.assertEqual(result.added, 1)
        self.assertEqual(len(list(uploads.glob("*.csv"))), 3)
        self.assertFalse(self.users.is_active(self.student_id))
        self.assertIsNotNone(self.users.get_by_messenger_id("30003"))
        with get_connection(self.db) as conn:
            logged = conn.execute(
                "SELECT details FROM action_log WHERE action='lists_uploaded' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(json.loads(logged["details"])["filename"], "users3.csv")

    def test_week2_csv_validation_and_masking(self):
        service = ListService(self.users, self.specialists, self.logs, self.root / "uploads",
                              conn_factory=functools.partial(get_connection, self.db))
        source = self.root / "bad.csv"
        source.write_text(
            "full_name,course,stream,role,messenger_id\n"
            "No ID,1,A,student,\n"
            "Bad role,1,A,alien,777\n",
            encoding="utf-8",
        )
        report = service.validate(service.parse(source))
        self.assertEqual(report.error_count, 2)
        self.assertEqual([line for line, _ in report.errors], [2, 3])
        with self.assertRaises(InvalidCSVError):
            service.parse(self.root / "missing.csv")
        self.logs.log(
            self.student_id, "test_mask", "user", self.student_id,
            {"full_name": "Иван Иванов", "messenger_id": "12345678", "comment": "secret"},
        )
        with get_connection(self.db) as conn:
            details = json.loads(conn.execute(
                "SELECT details FROM action_log WHERE action='test_mask'"
            ).fetchone()["details"])
        self.assertEqual(details, {
            "full_name": "И***", "messenger_id": "***5678", "comment": "***"
        })

    def test_week2_booking_and_waitlist_helpers(self):
        bookings = RepoBookings(self.db)
        booking_id = bookings.create(self.slot1, self.student_id, "private")
        self.assertTrue(bookings.has_active(self.student_id, self.slot1))
        self.assertEqual(bookings.get_by_slot(self.slot1)[-1]["id"], booking_id)
        self.assertTrue(bookings.set_reminded(booking_id, "2030-01-01T00:00:00Z"))
        self.assertEqual(bookings.find_unconfirmed_expired("2999-01-01T00:00:00Z")[0]["id"], booking_id)
        self.assertEqual(bookings.cancel_by_slot(self.slot1), [self.student_id])
        waitlist = RepoWaitlist(self.db)
        entry = waitlist.insert(slot_id=self.slot2, student_id=self.student_id)
        self.assertEqual(waitlist.first_waiting(self.slot2)["id"], entry)
        self.assertEqual(waitlist.position(self.student_id, self.slot2), 1)

    def test_week3_attendance_and_slot_load(self):
        reports = ReportService(functools.partial(get_connection, self.db), self.root / "reports")
        attendance = reports.attendance("2030-01-12", "2030-01-12")
        self.assertEqual(attendance.rows[0]["attended"], 1)
        self.assertEqual(attendance.rows[0]["no_show"], 1)
        self.assertEqual(attendance.rows[0]["no_show_rate"], 50.0)
        self.assertTrue(attendance.csv_path.exists())
        load = reports.slot_load("2030-01-12", "2030-01-12", export=False)
        self.assertEqual(load.rows[0]["total_slots"], 2)
        self.assertEqual(load.rows[0]["occupied"], 1)
        self.assertEqual(load.rows[0]["free"], 1)

    def test_week3_queue_and_cancellations(self):
        reports = ReportService(functools.partial(get_connection, self.db), self.root / "reports")
        queue = reports.queue_length("2030-01-12", "2030-01-12", export=False)
        self.assertEqual(queue.rows[0]["max_length"], 2)
        self.assertEqual(queue.rows[0]["average_length"], 1.0)
        self.logs.log_cancellation(self.student_id, 11, "просьба студента")
        cancellation = reports.cancellations(
            __import__("datetime").date.today().isoformat(),
            __import__("datetime").date.today().isoformat(),
            export=False,
        )
        self.assertEqual(sum(row["count"] for row in cancellation.rows), 1)
        self.assertEqual(cancellation.rows[0]["cancelled_by"], "студент")

    def test_week3_period_validation(self):
        with self.assertRaises(ValueError):
            ReportService(functools.partial(get_connection, self.db)).attendance("2030-02-01", "2030-01-01", export=False)


if __name__ == "__main__":
    unittest.main()
