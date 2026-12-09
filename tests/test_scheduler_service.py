"""Проверки каркаса Scheduler без реального времени."""
import asyncio
import unittest
from datetime import datetime, timedelta, timezone

from services.scheduler_service import Scheduler


class SchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_stop_and_run_once(self):
        sched = Scheduler("token")
        calls: list[str] = []

        async def job():
            calls.append("hit")

        sched.register("job", interval_sec=3600, fn=job, run_at_startup=True)
        await sched.start()
        # дать циклу один тик
        for _ in range(20):
            if calls:
                break
            await asyncio.sleep(0.01)
        await sched.stop()
        self.assertGreaterEqual(calls.count("hit"), 1)

    async def test_is_running(self):
        sched = Scheduler("token")
        async def job(): ...
        sched.register("noop", interval_sec=60, fn=job, run_at_startup=True)
        self.assertFalse(sched.is_running())
        await sched.start()
        self.assertTrue(sched.is_running())
        await sched.stop()
        self.assertFalse(sched.is_running())

    async def test_task_exception_does_not_kill_loop(self):
        sched = Scheduler("token")
        calls: list[int] = []

        async def bad():
            calls.append(len(calls))
            if len(calls) == 1:
                raise RuntimeError("boom")

        sched.register("bad", interval_sec=0.05, fn=bad, run_at_startup=True)
        await sched.start()
        for _ in range(50):
            if len(calls) >= 2:
                break
            await asyncio.sleep(0.01)
        await sched.stop()
        self.assertGreaterEqual(len(calls), 2)


# ---------------- Задачи волны 1 (реальный SQLite, tmp-файл) ----------------

import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from db.database import get_connection
from db.repo_bookings import RepoBookings
from db.repo_slots import RepoSlots
from db.repo_users import RepoUsers
from db.repo_waitlist import RepoWaitlist
from services.booking_service import BookingService
from services.scheduler_service import (cleanup_offers, close_before_hour,
                                        expire_unconfirmed, offer_timeout,
                                        remind_day_before)
from services.slot_service import SlotService
from services.waitlist_service import WaitlistService


class FakeAdapter:
    """Записывает доставки: (messenger_id, текст)."""

    def __init__(self):
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, user_id, text, keyboard=None):
        self.sent.append((int(user_id), text))
        return True


class SchedulerJobsTests(unittest.IsolatedAsyncioTestCase):
    """Репозитории открывают отдельные соединения, поэтому tmp-файл, не :memory:."""

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()

        def _cleanup():
            import gc, time
            gc.collect(); time.sleep(0.05)
            tmp.cleanup()

        self.addCleanup(_cleanup)
        self.db_path = str(Path(tmp.name) / "jobs.sqlite3")
        conn = get_connection(self.db_path)
        try:
            conn.executescript(Path("db/schema.sql").read_text(encoding="utf-8"))
            for i in (1, 2, 3):
                conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(?,?,?,?)",
                             (i, f"10{i}", "student", f"Student {i}"))
            conn.execute("INSERT INTO users(id,messenger_id,role,full_name) VALUES(9,'999','specialist','Spec')")
            conn.execute("INSERT INTO specialists(id,user_id,type) VALUES(1,9,'psychologist')")
            conn.commit()
        finally:
            conn.close()
        self.repo_users = RepoUsers(self.db_path)
        self.repo_slots = RepoSlots(self.db_path)
        self.repo_bookings = RepoBookings(self.db_path)
        self.repo_waitlist = RepoWaitlist(self.db_path)
        self.adapter = FakeAdapter()
        # Фасады — классовое состояние, каждый тест переинициализирует под свою БД.
        BookingService.init(self.repo_slots, self.repo_bookings)
        WaitlistService.init(self.repo_slots, self.repo_waitlist, offer_timeout_min=30,
                             repo_bookings=self.repo_bookings, notify=self.adapter.send_message)
        SlotService.init(self.repo_slots, self.repo_bookings, repo_users=self.repo_users,
                         notify=self.adapter.send_message)
        self.deps = {
            "database": None,
            "repo_users": self.repo_users,
            "repo_slots": self.repo_slots,
            "repo_bookings": self.repo_bookings,
            "repo_waitlist": self.repo_waitlist,
            "repo_logs": None,
            "repo_specialists": None,
            "adapter": self.adapter,
            "settings": SimpleNamespace(CONFIRM_WINDOW_MIN=120, OFFER_TIMEOUT_MIN=30,
                                        CLOSE_BEFORE_MIN=60, TZ="UTC"),
            "booking_service": BookingService,
            "slot_service": SlotService,
            "waitlist_service": WaitlistService,
        }
        self.addCleanup(lambda: None)

    # --- помощники ---

    def _slot(self, start: datetime, status: str = "free") -> int:
        conn = get_connection(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO slots(specialist_id,start_at,end_at,status) VALUES(1,?,?,?)",
                (start.isoformat(), (start + timedelta(hours=1)).isoformat(), status))
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def _booking(self, slot_id: int, student_id: int, status: str = "booked") -> int:
        conn = get_connection(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO bookings(slot_id,student_id,status) VALUES(?,?,?)",
                (slot_id, student_id, status))
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def _wait_entry(self, slot_id: int, student_id: int, status: str = "waiting",
                    offered_at: datetime | None = None) -> int:
        conn = get_connection(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO waitlist(slot_id,student_id,status,offered_at) VALUES(?,?,?,?)",
                (slot_id, student_id, status,
                 offered_at.isoformat() if offered_at else None))
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def _booking_row(self, booking_id: int) -> dict:
        return self.repo_bookings.get_by_id(booking_id)

    def _wait_row(self, entry_id: int) -> dict:
        return self.repo_waitlist.get_by_id(entry_id)

    # --- 1. пустая БД: все задачи проходят и ничего не меняют ---

    async def test_empty_db_all_jobs_run_without_changes(self):
        for job in (remind_day_before, expire_unconfirmed, offer_timeout,
                    close_before_hour, cleanup_offers):
            await job(self.deps)  # не должно падать
        self.assertEqual(self.adapter.sent, [])
        self.assertEqual(self.repo_slots.list_starting_before("2999-01-01T00:00:00+00:00"), [])
        self.assertEqual(self.repo_bookings.list_for_reminder("2000-01-01T00:00:00+00:00",
                                                              "2999-01-01T00:00:00+00:00"), [])
        self.assertEqual(self.repo_waitlist.list_expired_offers("2999-01-01T00:00:00+00:00"), [])

    # --- 2. remind_day_before ---

    async def test_remind_sends_once_marks_reminded_and_is_idempotent(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=23, minutes=30))
        booking_id = self._booking(slot_id, 1)

        await remind_day_before(self.deps)
        self.assertEqual(len(self.adapter.sent), 1)
        mid, text = self.adapter.sent[0]
        self.assertEqual(mid, 101)  # messenger_id из users, не внутренний id
        self.assertIn("Напоминание", text)
        self.assertIn("Spec", text)
        self.assertIsNotNone(self._booking_row(booking_id)["reminded_at"])

        await remind_day_before(self.deps)  # повторный sweep: reminded_at уже стоит
        self.assertEqual(len(self.adapter.sent), 1)

    async def test_remind_skips_slot_outside_window(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=25))  # за пределами [23h, 24h]
        self._booking(slot_id, 1)
        await remind_day_before(self.deps)
        self.assertEqual(self.adapter.sent, [])

    # --- 3. expire_unconfirmed ---

    async def test_expire_unconfirmed_cancels_releases_and_notifies(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=1))  # внутри CONFIRM_WINDOW (120 мин)
        booking_id = self._booking(slot_id, 2, status="booked")

        await expire_unconfirmed(self.deps)
        self.assertEqual(self._booking_row(booking_id)["status"], "cancelled")
        self.assertEqual(self.repo_slots.get_by_id(slot_id)["status"], "free")
        self.assertEqual([mid for mid, _ in self.adapter.sent], [102])
        self.assertIn("не подтверждена", self.adapter.sent[0][1])

        await expire_unconfirmed(self.deps)  # повтор: отменять больше нечего
        self.assertEqual(len(self.adapter.sent), 1)

    async def test_expire_skips_confirmed_booking(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=1))
        booking_id = self._booking(slot_id, 2, status="confirmed")
        await expire_unconfirmed(self.deps)
        self.assertEqual(self._booking_row(booking_id)["status"], "confirmed")
        self.assertEqual(self.adapter.sent, [])

    # --- 4. offer_timeout ---

    async def test_offer_timeout_expires_offer_and_offers_next(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=5), status="free")
        stale = self._wait_entry(slot_id, 1, status="offered",
                                 offered_at=now - timedelta(minutes=31))
        waiting = self._wait_entry(slot_id, 2, status="waiting")

        await offer_timeout(self.deps)
        self.assertEqual(self._wait_row(stale)["status"], "expired")
        offered_row = self._wait_row(waiting)
        self.assertEqual(offered_row["status"], "offered")
        self.assertIsNotNone(offered_row["offered_at"])
        self.assertEqual([mid for mid, _ in self.adapter.sent], [101, 102])
        self.assertIn("истекл", self.adapter.sent[0][1])
        self.assertIn("освободилось", self.adapter.sent[1][1].lower())

        await offer_timeout(self.deps)  # идемпотентность: истёкших больше нет
        self.assertEqual(len(self.adapter.sent), 2)
        self.assertEqual(self._wait_row(waiting)["status"], "offered")

    # --- 5. close_before_hour ---

    async def test_close_before_hour_closes_slot_and_cancels_booking(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(minutes=30))  # <= now + CLOSE_BEFORE_MIN
        booking_id = self._booking(slot_id, 3, status="booked")

        await close_before_hour(self.deps)
        self.assertEqual(self.repo_slots.get_by_id(slot_id)["status"], "closed")
        self.assertEqual(self._booking_row(booking_id)["status"], "cancelled")
        self.assertEqual(len(self.adapter.sent), 1)
        self.assertEqual(self.adapter.sent[0][0], 103)
        self.assertIn("слот закрыт", self.adapter.sent[0][1])

    async def test_close_before_hour_skips_far_slot(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=3))  # за пределами часа
        await close_before_hour(self.deps)
        self.assertEqual(self.repo_slots.get_by_id(slot_id)["status"], "free")
        self.assertEqual(self.adapter.sent, [])

    # --- 6. исключение в задаче не ломает цикл ---

    async def test_broken_deps_job_exception_does_not_kill_loop(self):
        sched = Scheduler("token")
        sched.register_defaults({"adapter": FakeAdapter()})  # нет repo_*/сервисов
        await sched.start()
        try:
            for _ in range(30):
                if not sched.is_running():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(sched.is_running())
        finally:
            await sched.stop()
        self.assertFalse(sched.is_running())

    async def test_cleanup_offers_removes_only_old_expired(self):
        now = datetime.now(timezone.utc)
        slot_id = self._slot(now + timedelta(hours=5))
        old_expired = self._wait_entry(slot_id, 1, status="expired",
                                       offered_at=now - timedelta(days=31))
        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE waitlist SET created_at=? WHERE id=?",
                         ((now - timedelta(days=31)).isoformat(), old_expired))
            fresh = self._wait_entry(slot_id, 2, status="expired")
            conn.commit()
        finally:
            conn.close()

        await cleanup_offers(self.deps)
        self.assertIsNone(self.repo_waitlist.get_by_id(old_expired))
        self.assertIsNotNone(self.repo_waitlist.get_by_id(fresh))


if __name__ == "__main__":
    unittest.main()