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


if __name__ == "__main__":
    unittest.main()