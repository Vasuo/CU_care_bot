"""Неделя 3 (ядро): стресс-тест очереди, идемпотентность offer_next, гонки book/join.

Реальный SQLite во временном файле (не фейки). Гонки — на threading.Thread
с Barrier, чтобы оба запроса стартовали одновременно.
"""
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.waitlist import WaitlistService
from db.repo_bookings import RepoBookings
from db.repo_slots import RepoSlots
from db.repo_waitlist import RepoWaitlist
from services.booking_service import BookingService
from services.results import Codes


class Week3Base(unittest.TestCase):
    """Обвязка: временный файл БД, схема, пользователи, слоты, сервисы."""

    students_count = 16
    free_slots = 6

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
            conn.executescript(Path("db/schema.sql").read_text(encoding="utf-8"))
            self.clock_value = datetime.now(timezone.utc).replace(microsecond=0)
            for i in range(1, self.students_count + 1):
                conn.execute(
                    "INSERT INTO users(id,messenger_id,role,full_name) VALUES(?,?,?,?)",
                    (i, str(i), "student", f"Student {i}"))
            spec_id = self.students_count + 1
            conn.execute(
                "INSERT INTO users(id,messenger_id,role,full_name) VALUES(?,?,?,?)",
                (spec_id, str(spec_id), "specialist", "Spec"))
            conn.execute("INSERT INTO specialists(id,user_id,type) VALUES(1,?, 'mentor')",
                         (spec_id,))
            start = (self.clock_value + timedelta(days=2)).isoformat()
            end = (self.clock_value + timedelta(days=2, hours=1)).isoformat()
            # Слот 1 занят — под сценарий очереди; остальные свободны — под гонки book.
            conn.execute(
                "INSERT INTO slots(id,specialist_id,start_at,end_at,status) "
                "VALUES(1,1,?,?,'booked')", (start, end))
            for sid in range(2, self.free_slots + 2):
                conn.execute(
                    "INSERT INTO slots(id,specialist_id,start_at,end_at,status) "
                    "VALUES(?,1,?,?,'free')", (sid, start, end))
            conn.commit()
        finally:
            conn.close()
        self.repo_slots = RepoSlots(self.db_path)
        self.repo_bookings = RepoBookings(self.db_path)
        self.repo_waitlist = RepoWaitlist(self.db_path)
        self.waitlist = WaitlistService(
            self.repo_waitlist, self.repo_slots, self.repo_bookings,
            lambda: self.clock_value, offer_timeout_min=30)
        self.bookings = BookingService
        BookingService.init(self.repo_slots, self.repo_bookings,
                            clock=lambda: self.clock_value, close_before_min=60)

    def _waiting_students(self, slot_id):
        return [int(r["student_id"]) for r in self.repo_waitlist.list_by_slot_ordered(slot_id)]

    def _count_waitlist_status(self, slot_id):
        from db.database import get_connection
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM waitlist WHERE slot_id=? GROUP BY status",
                (slot_id,)).fetchall()
        return {r["status"]: int(r["n"]) for r in rows}

    def _run_race(self, fns):
        """Параллельный запуск fns: все потоки стартуют одновременно через Barrier."""
        barrier = threading.Barrier(len(fns))
        results = [None] * len(fns)

        def runner(idx, fn):
            barrier.wait()
            try:
                results[idx] = fn()
            except Exception as exc:  # исключение возвращаем как результат для проверки
                results[idx] = exc

        threads = [threading.Thread(target=runner, args=(i, fn)) for i, fn in enumerate(fns)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for r in results:
            self.assertNotIsInstance(r, Exception, msg=f"поток упал: {r!r}")
        return results


class QueueStressTests(Week3Base):
    """3.2: 12+ студентов, выход из середины, оффер/expire, полный дренаж."""

    def test_12_students_full_lifecycle_no_gaps_and_no_stuck_offers(self):
        # 1. 12 студентов встают в очередь: позиции 1..12 без дыр.
        for i in range(1, 13):
            res = self.waitlist.join(i, 1)
            self.assertEqual(res.code, "WAITLIST_JOINED")
            self.assertEqual(res.data["position"], i)
        self.assertEqual(self._waiting_students(1), list(range(1, 13)))

        # 2. Выход из середины: позиции пересчитываются без дыр.
        self.assertEqual(self.waitlist.leave(7, 1).code, "WAITLIST_LEFT")
        self.assertEqual(self._waiting_students(1), [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12])

        # 3. Новый студент встаёт в конец очереди.
        res = self.waitlist.join(13, 1)
        self.assertEqual(res.data["position"], 12)

        # 4. Слот освобождается: оффер уходит первому, повторный offer_next идемпотентен.
        self.assertTrue(self.repo_slots.release(1))
        first = self.waitlist.offer_next(1)
        self.assertEqual(first.code, "OK")
        self.assertEqual(first.data["student_id"], 1)
        again = self.waitlist.offer_next(1)
        self.assertEqual(again.data["entry_id"], first.data["entry_id"])

        # 5. Первый принимает: accept + book; повторный оффер — SLOT_TAKEN, залипания нет.
        self.assertEqual(self.waitlist.accept(first.data["entry_id"]).code, "OK")
        booked = self.bookings.book(1, 1)
        self.assertEqual(booked.code, Codes.BOOKED)
        self.assertEqual(self.repo_slots.get_by_id(1)["status"], "booked")
        self.assertEqual(self.waitlist.offer_next(1).code, Codes.SLOT_TAKEN)

        # 6. Студент отменяет бронь: слот возвращается в пул свободных (регрессия на фикс release).
        self.assertEqual(self.bookings.cancel(1, booked.data["booking_id"]).code, Codes.OK)
        self.assertEqual(self.repo_slots.get_by_id(1)["status"], "free")

        # 7. Дренаж очереди: оффер → истечение → следующий. offer_next не залипает на expired.
        expected = [2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13]
        for step, student_id in enumerate(expected):
            offer = self.waitlist.offer_next(1)
            self.assertEqual(offer.code, "OK", msg=f"шаг {step}: оффер не выдан")
            self.assertEqual(offer.data["student_id"], student_id,
                             msg=f"шаг {step}: оффер достался не первому в очереди")
            self.clock_value += timedelta(minutes=31)
            self.assertEqual(self.waitlist.expire(offer.data["entry_id"]).code, "OK")
            self.assertFalse(self.repo_waitlist.has_active_offer(1),
                             msg=f"шаг {step}: активный оффер остался после expire")
            self.assertEqual(len(self._waiting_students(1)), len(expected) - step - 1)

        # 8. Очередь пуста: офферов больше нет, остались только accepted/expired.
        self.assertEqual(self.waitlist.offer_next(1).code, Codes.NOT_FOUND)
        self.assertEqual(self._waiting_students(1), [])
        self.assertEqual(self._count_waitlist_status(1),
                         {"expired": 12, "accepted": 1})


class BookingRaceTests(Week3Base):
    """3.3: два студента одновременно бронируют один слот."""

    students_count = 4
    free_slots = 6

    def test_two_students_book_same_slot_exactly_one_wins(self):
        for slot_id in range(2, self.free_slots + 2):
            results = self._run_race([
                lambda s=slot_id: self.bookings.book(1, s),
                lambda s=slot_id: self.bookings.book(2, s),
            ])
            codes = {r.code for r in results}
            self.assertEqual(codes, {Codes.BOOKED, Codes.SLOT_TAKEN},
                             msg=f"слот {slot_id}: коды {codes}")
            self.assertEqual(self.repo_slots.get_by_id(slot_id)["status"], "booked")
            active = self.repo_bookings.list_active_by_slot(slot_id)
            self.assertEqual(len(active), 1, msg=f"слот {slot_id}: {len(active)} активных броней")

    def test_same_student_double_book_creates_single_booking(self):
        results = self._run_race([
            lambda: self.bookings.book(1, 2),
            lambda: self.bookings.book(1, 2),
        ])
        codes = [r.code for r in results]
        self.assertEqual(codes.count(Codes.BOOKED), 1)
        self.assertEqual(codes.count(Codes.DUPLICATE) + codes.count(Codes.SLOT_TAKEN), 1)
        self.assertEqual(len(self.repo_bookings.list_active_by_slot(2)), 1)


class WaitlistJoinRaceTests(Week3Base):
    """3.3: два студента одновременно встают в очередь."""

    students_count = 6
    free_slots = 4

    def test_two_students_join_concurrently_positions_1_and_2(self):
        rounds = [(1, (1, 2)), (2, (2, 3)), (3, (4, 5))]
        for slot_id, (a, b) in rounds:
            if slot_id != 1:
                # join разрешён только на booked/closed слотах — бронируем свободный.
                self.assertEqual(self.bookings.book(1, slot_id).code, Codes.BOOKED)
            results = self._run_race([
                lambda s=a, sl=slot_id: self.waitlist.join(s, sl),
                lambda s=b, sl=slot_id: self.waitlist.join(s, sl),
            ])
            for r in results:
                self.assertEqual(r.code, "WAITLIST_JOINED", msg=f"слот {slot_id}: {r.code}")
            self.assertEqual(sorted(r.data["position"] for r in results), [1, 2],
                             msg=f"слот {slot_id}: позиции {results}")
            self.assertEqual(len(self._waiting_students(slot_id)), 2)

    def test_same_student_double_join_creates_single_entry(self):
        results = self._run_race([
            lambda: self.waitlist.join(1, 1),
            lambda: self.waitlist.join(1, 1),
        ])
        codes = [r.code for r in results]
        self.assertEqual(codes.count("WAITLIST_JOINED"), 1, msg=f"коды: {codes}")
        self.assertEqual(codes.count("DUPLICATE"), 1, msg=f"коды: {codes}")
        self.assertEqual(len(self._waiting_students(1)), 1)


if __name__ == "__main__":
    unittest.main()
