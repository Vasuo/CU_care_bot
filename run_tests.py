"""Единая точка запуска тестов. Выставляет env до импорта модулей проекта.

Использование:  python run_tests.py [-v]
"""
import os
import sys
import unittest

os.environ.setdefault("BOT_TOKEN", "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
os.environ.setdefault("DB_PATH", ":memory:")
os.environ.setdefault("ADMIN_SEED_IDS", "123")
os.environ.setdefault("MESSENGER", "telegram")

if __name__ == "__main__":
    verbosity = 2 if "-v" in sys.argv else 1
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir="tests", top_level_dir=".")
    runner = unittest.TextTestRunner(verbosity=verbosity)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)