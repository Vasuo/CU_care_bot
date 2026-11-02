"""Гарантирует env для тестов. Импортируется unittest discover'ом автоматически,
если файл лежит рядом с тестами — но для надёжности вызываем при импорте test_week1."""
import os

os.environ.setdefault("BOT_TOKEN", "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
os.environ.setdefault("DB_PATH", ":memory:")
os.environ.setdefault("ADMIN_SEED_IDS", "123")