import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from db.database import init_db, connection
from db.repo_users import RepoUsers
from db.repo_specialists import SpecialistRepository
from db.repo_logs import RepoLogs
from core.lists import ListService
from handlers.staff_ports import StaffPorts
from services.user_service import UserService
from scripts.backup_db import backup_database


class IvanTasksTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "bot.db"
        init_db(self.db)
        self.users = RepoUsers(str(self.db))
        self.specialists = SpecialistRepository(str(self.db))
        self.logs = RepoLogs(str(self.db))
        self.admin_id = self.users.create("9001", "admin", "Администратор")
        self.student_id = self.users.create("1001", "student", "Старый студент")
        UserService.init(type("DB", (), {"db_path": str(self.db)})())

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_lists_accepts_bytes_and_saves_upload(self):
        from db.database import connection as db_connection
        service = ListService(self.users, self.specialists, self.logs,
                            self.root / "uploads",
                            conn_factory=lambda: db_connection(str(self.db)))
        ports = StaffPorts(list_service=service, repo_users=self.users,
                           user_service=UserService, db_path=str(self.db))
        content = ("full_name,course,stream,role,messenger_id\n"
                   "Новый студент,2,А,student,2002\n").encode("utf-8")
        result = ports.import_lists(self.admin_id, "students.csv", content)
        self.assertEqual(result.code, "UPLOAD_SUCCESS")
        self.assertEqual(result.data["added"], 1)
        self.assertTrue((self.root / "uploads" / "students.csv").exists())
        self.assertFalse(self.users.is_active(self.student_id))
        with connection(str(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM upload_log").fetchone()[0], 1)

    def test_list_admins_requires_admin_and_masks_messenger_id(self):
        ports = StaffPorts(repo_users=self.users, user_service=UserService)
        admins = ports.list_admins(self.admin_id)
        self.assertEqual(admins[0]["full_name"], "Администратор")
        self.assertEqual(admins[0]["messenger_id"], "***9001")
        with self.assertRaises(PermissionError):
            ports.list_admins(self.student_id)

    def test_backup_rotation_integrity_and_restore(self):
        backup_dir = self.root / "backups"
        with connection(str(self.db)) as conn:
            conn.execute("INSERT INTO users(messenger_id,role,full_name) VALUES('3003','student','Для бэкапа')")
        created = []
        for _ in range(4):
            created.append(backup_database(self.db, backup_dir, keep=3))
        self.assertEqual(len(list(backup_dir.glob("bot_*.db"))), 3)
        latest = sorted(backup_dir.glob("bot_*.db"))[-1]
        conn = sqlite3.connect(latest)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users WHERE messenger_id='3003'").fetchone()[0], 1)
        finally:
            conn.close()
        restored = self.root / "restored.db"
        src = sqlite3.connect(latest)
        dst = sqlite3.connect(restored)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        conn = sqlite3.connect(restored)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
