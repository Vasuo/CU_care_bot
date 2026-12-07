"""Read models for Vova's UI ports. SQL stays in the repository layer.

These queries do not change the team's booking/queue business logic or APIs.
"""
from db.database import connection


class UIRepository:
    def __init__(self, db):
        self.db_path = getattr(db, "db_path", db)

    def list_specialists(self):
        with connection(self.db_path) as conn:
            return [dict(row) for row in conn.execute(
                "SELECT sp.id, u.full_name, sp.type FROM specialists sp "
                "JOIN users u ON u.id=sp.user_id WHERE u.active=1 AND u.role='specialist' "
                "ORDER BY u.full_name, sp.id")]

    def list_bookings(self, student_id):
        with connection(self.db_path) as conn:
            return [dict(row) for row in conn.execute(
                "SELECT b.id, b.slot_id, s.start_at, u.full_name AS specialist, "
                "sp.type AS specialist_type, b.status, b.notified "
                "FROM bookings b JOIN slots s ON s.id=b.slot_id "
                "JOIN specialists sp ON sp.id=s.specialist_id "
                "JOIN users u ON u.id=sp.user_id "
                "WHERE b.student_id=? AND b.status IN "
                "('booked','confirmed','cancelled','completed','no_show') "
                "ORDER BY julianday(s.start_at), b.id", (student_id,))]

    def slot_details(self, slot_id):
        with connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT s.*, u.full_name AS specialist, sp.type AS specialist_type "
                "FROM slots s JOIN specialists sp ON sp.id=s.specialist_id "
                "JOIN users u ON u.id=sp.user_id WHERE s.id=?", (slot_id,)).fetchone()
            return dict(row) if row is not None else None

    def list_booked(self, filters):
        allowed = {"specialist_type", "specialist_id", "from_at", "to_at"}
        if set(filters) - allowed:
            raise ValueError("Unknown slot filters")
        sql = (
            "SELECT s.id, s.id AS slot_id, s.start_at, u.full_name AS specialist, "
            "sp.type AS specialist_type FROM slots s "
            "JOIN specialists sp ON sp.id=s.specialist_id "
            "JOIN users u ON u.id=sp.user_id WHERE s.status='booked'"
        )
        params = []
        for key, clause in (
            ("specialist_type", "sp.type=?"), ("specialist_id", "s.specialist_id=?"),
            ("from_at", "julianday(s.start_at)>=julianday(?)"),
            ("to_at", "julianday(s.start_at)<=julianday(?)"),
        ):
            if key in filters:
                sql += " AND " + clause
                value = filters[key]
                params.append(value.isoformat() if hasattr(value, "isoformat") else value)
        sql += " ORDER BY julianday(s.start_at), s.id"
        with connection(self.db_path) as conn:
            return [dict(row) for row in conn.execute(sql, params)]
