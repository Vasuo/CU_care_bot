import unittest
from datetime import date, datetime, time, timezone

from core.slots import BulkTemplate, SlotService


class FakeRepoSlots:
    def __init__(self):
        self.rows = {}
        self.next_id = 1

    def create(self, **row):
        slot_id = self.next_id
        self.next_id += 1
        self.rows[slot_id] = {"id": slot_id, **row}
        return slot_id

    def get_by_id(self, slot_id):
        return self.rows.get(slot_id)

    def edit(self, slot_id, start_at, end_at):
        if slot_id not in self.rows:
            return False
        self.rows[slot_id].update(start_at=start_at, end_at=end_at)
        return True

    def delete(self, slot_id):
        row = self.rows.get(slot_id)
        if not row or row["status"] != "free":
            return False
        del self.rows[slot_id]
        return True

    def list_free(self, filters):
        return [row for row in self.rows.values()
                if row["status"] == "free"
                and row["specialist_id"] == filters.get("specialist_id", row["specialist_id"])
                and row["specialist_type"] == filters.get("specialist_type", row["specialist_type"])
                and row["start_at"] >= filters["from_at"]
                and row["start_at"] <= filters["to_at"]]

    def list_by_specialist(self, specialist_id, period):
        return [row for row in self.rows.values() if row["specialist_id"] == specialist_id
                and row["start_at"] < period["to_at"] and row["end_at"] > period["from_at"]]

    def bulk_insert(self, slots):
        return [self.create(**slot) for slot in slots]


class SlotServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2029, 12, 15, tzinfo=timezone.utc)
        self.repo = FakeRepoSlots()
        self.service = SlotService(self.repo, object(), clock=lambda: self.now)

    def test_create_valid_and_invalid(self):
        valid = self.service.create(7, datetime(2030, 1, 1, 10), datetime(2030, 1, 1, 11))
        self.assertEqual(valid.code, "OK")
        self.assertEqual(self.repo.rows[valid.data["slot_id"]]["status"], "free")
        self.assertEqual(self.service.create(7, datetime(2030, 1, 1, 11),
                                             datetime(2030, 1, 1, 10)).code, "INVALID")
        self.assertEqual(self.service.create(7, datetime(2029, 1, 1),
                                             datetime(2029, 1, 1, 1)).code, "INVALID")

    def test_delete_booked_is_forbidden(self):
        slot_id = self.repo.create(specialist_id=7, start_at="2030-01-01T10:00:00+00:00",
                                   end_at="2030-01-01T11:00:00+00:00", status="booked")
        self.assertEqual(self.service.delete(slot_id).code, "FORBIDDEN")
        self.assertIn(slot_id, self.repo.rows)

    def test_edit_booked_requires_force(self):
        slot_id = self.repo.create(specialist_id=7, start_at="2030-01-01T10:00:00+00:00",
                                   end_at="2030-01-01T11:00:00+00:00", status="booked")
        start, end = datetime(2030, 1, 2, 10), datetime(2030, 1, 2, 11)
        self.assertEqual(self.service.edit(slot_id, start, end).code, "FORBIDDEN")
        self.assertEqual(self.service.edit(slot_id, start, end, force=True).code, "OK")

    def test_list_free_applies_filters_and_local_timezone(self):
        self.repo.create(id=1, specialist_id=7, specialist="Имя Фамилия", specialist_type="mentor",
                         start_at="2030-01-02T10:00:00+00:00", end_at="2030-01-02T11:00:00+00:00",
                         status="free")
        self.repo.create(id=2, specialist_id=8, specialist="Другой", specialist_type="psychologist",
                         start_at="2030-01-02T10:00:00+00:00", end_at="2030-01-02T11:00:00+00:00",
                         status="free")
        rows = self.service.list_free({"specialist_type": "mentor", "specialist_id": 7})
        self.assertEqual([row.id for row in rows], [1])
        self.assertEqual(rows[0].specialist, "Имя Фамилия")
        self.assertEqual(rows[0].start_at.utcoffset().total_seconds(), 3 * 3600)

    def test_bulk_create_generates_slots_and_skips_conflicts(self):
        self.repo.create(specialist_id=7, start_at="2030-01-01T06:00:00+00:00",
                         end_at="2030-01-01T07:00:00+00:00", status="booked")
        template = BulkTemplate(
            specialist_id=7, date_start=date(2030, 1, 1), date_end=date(2030, 1, 1),
            time_start=time(9), time_end=time(11), duration_minutes=60,
            weekdays=[1], created_by=3,
        )
        results = self.service.bulk_create(template)
        self.assertEqual([result.code for result in results], ["CONFLICT", "OK"])
        self.assertEqual(sum(row["status"] == "free" for row in self.repo.rows.values()), 1)

    def test_bulk_create_creates_all_matching_slots(self):
        template = BulkTemplate(
            specialist_id=7, date_start=date(2030, 1, 1), date_end=date(2030, 1, 2),
            time_start=time(9), time_end=time(11), duration_minutes=60,
            weekdays=[1, 2],
        )
        results = self.service.bulk_create(template)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(result.code == "OK" for result in results))


if __name__ == "__main__":
    unittest.main()
