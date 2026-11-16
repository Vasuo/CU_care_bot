"""Интеграционный тест RepoWaitlist.offer_next на реальном SQLite (BEGIN IMMEDIATE)."""
import gc
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db.database import get_connection
from db.repo_slots import RepoSlots
from db.repo_waitlist import RepoWaitlist


class OfferNextIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        def _cleanup():
            gc.collect(); time.sleep(0.05)
            tmp.cleanup()
        self.addCleanup(_cleanup)
        self.db_path = str(Path(tmp.name) / "test.sqlite3")
        conn = get_connection(self.db_path)
        try:
            conn.executescript(Path("db/schema.sql").read_text(encoding="utf-8"))
            conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(1,'1','student','A')")
            conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(2,'2','student','B')")
            conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(3,'3','specialist','S')")
            conn.execute("INSERT INTO specialists(id,user_id,type) VALUES(1,3,'mentor')")
            start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
            end = (datetime.now(timezone.utc) + timedelta(days=2, hours=1)).isoformat()
            conn.execute("INSERT INTO slots(id,specialist_id,start_at,end_at,status) VALUES(1,1,?,?,'booked')",
                         (start, end))
            conn.commit()
        finally:
            conn.close()
        self.repo_slots = RepoSlots(self.db_path)
        self.repo_waitlist = RepoWaitlist(self.db_path)

    def test_offer_next_returns_oldest_and_is_idempotent(self):
        self.repo_waitlist.insert(slot_id=1, student_id=1, status="waiting")
        self.repo_waitlist.insert(slot_id=1, student_id=2, status="waiting")
        self.repo_slots.release(1)
        offered_at = datetime.now(timezone.utc).isoformat()
        first = self.repo_waitlist.offer_next(1, offered_at)
        self.assertEqual(first["student_id"], 1)
        again = self.repo_waitlist.offer_next(1, offered_at)
        self.assertEqual(again["id"], first["id"])
        self.assertTrue(self.repo_waitlist.has_active_offer(1))

    def test_offer_next_no_waiting_returns_none(self):
        self.repo_slots.release(1)
        self.assertIsNone(self.repo_waitlist.offer_next(1, datetime.now(timezone.utc).isoformat()))

    def test_offer_next_slot_not_free_returns_none(self):
        self.repo_waitlist.insert(slot_id=1, student_id=1, status="waiting")
        # слот 'booked', не 'free'
        self.assertIsNone(self.repo_waitlist.offer_next(1, datetime.now(timezone.utc).isoformat()))

    def test_expire_then_next_offer(self):
        self.repo_waitlist.insert(slot_id=1, student_id=1, status="waiting")
        self.repo_waitlist.insert(slot_id=1, student_id=2, status="waiting")
        self.repo_slots.release(1)
        first = self.repo_waitlist.offer_next(1, datetime.now(timezone.utc).isoformat())
        self.assertEqual(first["student_id"], 1)
        # истёк
        past = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
        self.assertTrue(self.repo_waitlist.expire_offer(first["id"], past))
        next_offer = self.repo_waitlist.offer_next(1, datetime.now(timezone.utc).isoformat())
        self.assertEqual(next_offer["student_id"], 2)


if __name__ == "__main__":
    unittest.main()