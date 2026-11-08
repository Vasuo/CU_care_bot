"""Тесты боевых репозиториев (версия Ивана, адаптированная под main)."""
import unittest
import tempfile
from pathlib import Path

from db.database import init_db, get_connection
from db.repo_slots import RepoSlots
from db.repo_bookings import RepoBookings
from db.repo_waitlist import RepoWaitlist
from db.repo_logs import RepoLogs


class RepositoriesTests(unittest.TestCase):
    def setUp(self):
        import tempfile, uuid
        fd, self.path = tempfile.mkstemp(prefix="cunitar_test_", suffix=".sqlite3")
        import os
        os.close(fd)
        init_db(self.path)
        with get_connection(self.path) as c:
            self.student = c.execute(
                "INSERT INTO users(messenger_id, role, full_name) VALUES('s1','student','Студент')"
            ).lastrowid
            spec_user = c.execute(
                "INSERT INTO users(messenger_id, role, full_name) VALUES('sp1','specialist','Спец')"
            ).lastrowid
            self.specialist = c.execute(
                "INSERT INTO specialists(user_id, type) VALUES(?, 'mentor')", (spec_user,)
            ).lastrowid
            self.slot = c.execute(
                "INSERT INTO slots(specialist_id, start_at, end_at, status) "
                "VALUES (?, '2030-01-01T10:00:00Z', '2030-01-01T10:30:00Z', 'free')",
                (self.specialist,),
            ).lastrowid

    def tearDown(self):
        import os
        try:
            os.unlink(self.path)
        except OSError:
            pass  # Windows держит файл — не валим тест, мусор в temp не страшен

    def test_schema_has_indexes(self):
        with get_connection(self.path) as c:
            names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertTrue({
            "idx_slots_status_start",
            "idx_slots_specialist_start",
            "idx_bookings_slot_status",
            "idx_bookings_student_status",
            "idx_waitlist_slot_status",
        } <= names)

    def test_slot_indexes_are_used_by_query_plans(self):
        with get_connection(self.path) as c:
            free_plan = " ".join(str(row[3]) for row in c.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM slots WHERE status='free' "
                "AND start_at>=? ORDER BY start_at LIMIT 10", ("2030-01-01T00:00:00Z",)
            ))
            specialist_plan = " ".join(str(row[3]) for row in c.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM slots WHERE specialist_id=? "
                "AND start_at<? ORDER BY start_at", (self.specialist, "2030-02-01T00:00:00Z")
            ))
        self.assertIn("idx_slots_status_start", free_plan)
        self.assertIn("idx_slots_specialist_start", specialist_plan)

    def test_slots_try_book_release_get(self):
        repo = RepoSlots(self.path)
        self.assertTrue(repo.try_book(self.slot))
        self.assertFalse(repo.try_book(self.slot))
        self.assertTrue(repo.release(self.slot))
        self.assertFalse(repo.release(self.slot))
        self.assertEqual(repo.get(self.slot)["status"], "free")

    def test_slots_close_booked_slot(self):
        repo = RepoSlots(self.path)
        self.assertTrue(repo.try_book(self.slot))
        self.assertTrue(repo.close(self.slot))  # закрытие занятого слота
        self.assertEqual(repo.get(self.slot)["status"], "closed")

    def test_slots_edit_delete_list_by_specialist_and_bulk_insert(self):
        repo = RepoSlots(self.path)
        self.assertTrue(repo.edit(self.slot, "2030-01-02T10:00:00Z", "2030-01-02T10:30:00Z"))
        self.assertEqual(repo.get_by_id(self.slot)["start_at"], "2030-01-02T10:00:00Z")
        rows = repo.list_by_specialist(self.specialist, {
            "from_at": "2030-01-02T09:00:00Z", "to_at": "2030-01-03T00:00:00Z",
        })
        self.assertEqual([row["id"] for row in rows], [self.slot])
        ids = repo.bulk_insert([{
            "specialist_id": self.specialist,
            "start_at": "2030-01-03T10:00:00Z",
            "end_at": "2030-01-03T10:30:00Z",
        }])
        self.assertEqual(len(ids), 1)
        self.assertTrue(repo.delete(ids[0]))
        self.assertIsNone(repo.get_by_id(ids[0]))

    def test_slots_list_free_returns_specialist_name(self):
        repo = RepoSlots(self.path)
        rows = repo.list_free()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["specialist"], "Спец")
        self.assertEqual(rows[0]["specialist_type"], "mentor")

    def test_bookings_crud(self):
        repo = RepoBookings(self.path)
        bid = repo.insert(slot_id=self.slot, student_id=self.student)
        self.assertEqual(repo.get_by_id(bid)["id"], bid)
        self.assertEqual(repo.get_active_by_student(self.student, self.slot)["id"], bid)
        self.assertEqual(repo.list_active_by_slot(self.slot)[0]["id"], bid)
        self.assertEqual(repo.list_not_notified(self.student)[0]["id"], bid)
        self.assertTrue(repo.set_notified(bid, True))
        self.assertEqual(repo.list_not_notified(self.student), [])
        self.assertTrue(repo.mark_reminded(bid, "2030-01-01T00:00:00Z"))
        self.assertTrue(repo.update_status(bid, "cancelled"))
        self.assertEqual(repo.get_by_id(bid)["status"], "cancelled")

    def test_waitlist_positions(self):
        repo = RepoWaitlist(self.path)
        first = repo.insert(slot_id=self.slot, student_id=self.student)
        self.assertEqual(repo.my_position(self.slot, self.student), 1)
        self.assertEqual(repo.list_by_slot_ordered(self.slot)[0]["id"], first)
        self.assertTrue(repo.update_status(first, "expired"))
        self.assertIsNone(repo.my_position(self.slot, self.student))

    def test_logs(self):
        repo = RepoLogs(self.path)
        repo.log_action(None, "test", "slot", self.slot, "details")
        self.assertEqual(repo.list_uploads(), [])


if __name__ == "__main__":
    unittest.main()
