"""Domain waitlist service integration tests using a temporary SQLite database."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.waitlist import WaitlistService
from db.repo_slots import RepoSlots
from db.repo_waitlist import RepoWaitlist


class WaitlistDomainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        def _cleanup():
            import gc, time
            gc.collect(); time.sleep(0.05)
            tmp.cleanup()
        self.addCleanup(_cleanup)
        self.db_path = str(Path(tmp.name) / "test.sqlite3")
        from db.database import get_connection
        conn = get_connection(self.db_path)
        try:
            schema = Path("db/schema.sql").read_text(encoding="utf-8")
            conn.executescript(schema)
            for i in range(1, 7):
                conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(?,?,?,?)",
                             (i, str(i), "student", f"Student {i}"))
            conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(7,'7','specialist','Spec')")
            conn.execute("INSERT INTO specialists(id,user_id,type) VALUES(1,7,'mentor')")
            start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
            end = (datetime.now(timezone.utc) + timedelta(days=2, hours=1)).isoformat()
            conn.execute("INSERT INTO slots(id,specialist_id,start_at,end_at,status) VALUES(1,1,?,?,?)",
                         (start, end, "booked"))
            conn.commit()
        finally:
            conn.close()
        self.clock_value = datetime.now(timezone.utc)
        self.repo_slots = RepoSlots(self.db_path)
        self.repo_waitlist = RepoWaitlist(self.db_path)
        self.service = WaitlistService(self.repo_waitlist, self.repo_slots, object(),
                                       lambda: self.clock_value, offer_timeout_min=30)

    def test_join_requires_booked_or_closed_slot_and_rejects_duplicate(self):
        self.assertEqual(self.service.join(1, 1).code, "WAITLIST_JOINED")
        self.assertEqual(self.service.join(1, 1).code, "DUPLICATE")
        self.repo_slots.release(1)
        self.assertEqual(self.service.join(2, 1).code, "FORBIDDEN")
        self.repo_slots.close(1)
        self.assertEqual(self.service.join(2, 1).code, "WAITLIST_JOINED")

    def test_offer_is_oldest_and_repeat_is_idempotent(self):
        self.service.join(1, 1)
        self.service.join(2, 1)
        self.repo_slots.release(1)
        first = self.service.offer_next(1)
        again = self.service.offer_next(1)
        self.assertEqual(first.data["student_id"], 1)
        self.assertEqual(again.data["entry_id"], first.data["entry_id"])
        self.assertTrue(self.repo_waitlist.has_active_offer(1))

    def test_position_recalculates_after_leaving_middle_and_first_gets_offer(self):
        for student_id in range(1, 6):
            self.service.join(student_id, 1)
        self.assertEqual(self.service.leave(3, 1).code, "WAITLIST_LEFT")
        self.assertEqual([self.service.my_position(i, 1) for i in (1, 2, 4, 5)], [1, 2, 3, 4])
        self.repo_slots.release(1)
        self.assertEqual(self.service.offer_next(1).data["student_id"], 1)

    def test_expired_offer_releases_next_position_after_timeout(self):
        self.service.join(1, 1)
        self.service.join(2, 1)
        self.repo_slots.release(1)
        first = self.service.offer_next(1)
        self.assertEqual(self.service.expire(first.data["entry_id"]).code, "NOT_FOUND")
        self.clock_value += timedelta(minutes=31)
        self.assertEqual(self.service.expire(first.data["entry_id"]).code, "OK")
        next_offer = self.service.offer_next(1)
        self.assertEqual(next_offer.data["student_id"], 2)

    def test_notify_segment_returns_waiting_students_only_and_list_my_has_status(self):
        self.service.join(1, 1)
        self.service.join(2, 1)
        self.assertEqual(self.service.notify_segment(1), [1, 2])
        self.assertEqual(self.service.list_my(1)[0].status, "waiting")


if __name__ == "__main__":
    unittest.main()
