"""Точка входа CLI — запускает main.py из корневой папки."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.main import main

if __name__ == "__main__":
    result = asyncio.run(main())
    sys.exit(result)
