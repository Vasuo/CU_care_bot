"""Unit-тесты WaitlistService на in-memory репозиториях."""
import unittest
from datetime import datetime, timedelta, timezone

from db.database import Database
from db.repo_slots import RepoSlots
from db.repo_waitlist import RepoWaitlist
from services.results import Codes
from services.waitlist_service import WaitlistService


class FakeRepoSlots(RepoSlots):
    def __init__(self, db):
        super().__init__(db)
        self._db = db

    def get(self, slot_id):
        return self._db.fetchone("SELECT * FROM slots WHERE id=?", (slot_id,))


class FakeRepoWaitlist(RepoWaitlist):
    def __init__(self, db):
        super().__init__(db)
        self._db = db

    def list_by_slot_ordered(self, slot_id):
        return self._db.fetchall(
            "SELECT * FROM waitlist WHERE slot_id=? ORDER BY created_at, id",
            (slot_id,),
        )

    def insert(self, **kw):
        cur = self._db._conn.execute(
            "INSERT INTO waitlist(slot_id, student_id, status) VALUES(?,?, 'waiting')",
            (kw["slot_id"], kw["student_id"]),
        )
        return cur.lastrowid

    def update_status(self, entry_id, status):
        cur = self._db._conn.execute(
            "UPDATE waitlist SET status=? WHERE id=?", (status, entry_id)
        )
        return cur.rowcount == 1


def _setup():
    db = Database(":memory:")
    from pathlib import Path
    db.executescript(Path("schema.sql").read_text(encoding="utf-8"))
    for mid, role, name in (("1", "student", "A"), ("2", "student", "B"), ("3", "student", "C"),
                            ("9", "specialist", "Spec")):
        db.execute(
            "INSERT INTO users(messenger_id, role, full_name) VALUES(?,?,?)",
            (mid, role, name),
        )
    db.execute("INSERT INTO specialists(user_id, type) VALUES(4, 'mentor')")
    start = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=2, hours=1)).isoformat()
    db.execute(
        "INSERT INTO slots(specialist_id, start_at, end_at, status) VALUES(1, ?, ?, 'free')",
        (start, end),
    )
    return db, FakeRepoSlots(db), FakeRepoWaitlist(db)


class WaitlistServiceTests(unittest.TestCase):
    def _svc(self):
        db, rs, rw = _setup()
        WaitlistService.init(rs, rw)
        return db, rs, rw

    def test_join_positions(self):
        self._svc()
        r1 = WaitlistService.join(1, 1)
        r2 = WaitlistService.join(1, 2)
        r3 = WaitlistService.join(1, 3)
        self.assertEqual(r1.code, Codes.WAITLIST_JOINED)
        self.assertEqual(r1.data["position"], 1)
        self.assertEqual(r2.data["position"], 2)
        self.assertEqual(r3.data["position"], 3)

    def test_duplicate_join(self):
        self._svc()
        WaitlistService.join(1, 1)
        self.assertEqual(WaitlistService.join(1, 1).code, Codes.DUPLICATE)

    def test_leave_and_position_shift(self):
        self._svc()
        WaitlistService.join(1, 1)
        WaitlistService.join(1, 2)
        WaitlistService.join(1, 3)
        self.assertEqual(WaitlistService.leave(1, 2).code, Codes.WAITLIST_LEFT)
        # 3-й стал 2-м
        self.assertEqual(WaitlistService.my_position(1, 3), 2)

    def test_offer_next_when_free(self):
        self._svc()
        WaitlistService.join(1, 1)
        WaitlistService.join(1, 2)
        r = WaitlistService.offer_next(1)
        self.assertEqual(r.code, Codes.OK)
        self.assertEqual(r.data["student_id"], 1)

    def test_offer_next_when_slot_booked(self):
        db, _, _ = self._svc()
        db.execute("UPDATE slots SET status='booked' WHERE id=1")
        WaitlistService.join(1, 1)
        self.assertEqual(WaitlistService.offer_next(1).code, Codes.SLOT_TAKEN)

    def test_offer_next_empty(self):
        self._svc()
        self.assertEqual(WaitlistService.offer_next(1).code, Codes.NO_SLOTS)

    def test_accept_expire(self):
        _, _, _ = self._svc()
        WaitlistService.join(1, 1)
        r = WaitlistService.offer_next(1)
        self.assertEqual(WaitlistService.accept(r.data["entry_id"]).code, Codes.OK)
        WaitlistService.join(1, 2)
        r2 = WaitlistService.offer_next(1)
        self.assertEqual(WaitlistService.expire(r2.data["entry_id"]).code, Codes.OK)

    def test_notify_segment_only_offered(self):
        self._svc()
        WaitlistService.join(1, 1)
        WaitlistService.join(1, 2)
        r = WaitlistService.offer_next(1)
        sent: list[tuple[int, str]] = []
        touched = WaitlistService.notify_segment(1, lambda sid, text: sent.append((sid, text)))
        self.assertEqual(touched, [1])
        self.assertEqual(sent[0][0], 1)


if __name__ == "__main__":
    unittest.main()