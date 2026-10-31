"""
Handlers для специалистов и админов (Владимир — мои задачи).
Неделя 3 — заглушки: легко заменяются на реализацию.

  3.1. `handlers/specialist.py` — слоты, bulk_create, upload, /admins
  3.2. `handlers/admin.py` — слоты, bulk_create, upload, /admins

TODO (Владимир): реализовать handlers specialist.py и admin.py на неделе 3.
"""

from __future__ import annotations

import aiogram
from aiogram.types import CallbackQuery, Message

from ..messenger.keyboards import Callback, keyboards


# ================= ================

# specialist.py (неделя 3) — заглушки

@router.callback(Callback.ADMIN_UPLOAD, handler="specialist_upload")
async def specialist_upload(callback: CallbackQuery) -> None:
    """Upload списков (неделя 3, Владимир)."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): upload (specialist.py)")


@router.message(lambda m: m.content_type == "document", handler="specialist_upload_document")
async def specialist_upload_document(message: Message) -> None:
    """Загрузка файла специалистом (неделя 3)."""
    await message.answer("ЗАГЛУШКА (неделя 3, Владимир): жду файл")


@router.callback(Callback.ADMIN_CREATE_SLOTS, handler="specialist_create_slots")
async def specialist_create_slots(callback: CallbackQuery) -> None:
    """Создать слоты / bulk_create (неделя 3, Владимир)."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): create slots / bulk_create")


@router.callback(Callback.ADMIN_USERS, handler="specialist_admins")
async def specialist_admins(callback: CallbackQuery) -> None:
    """/admins (неделя 3, Владимир)."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): /admins")


# ================= ================

# admin.py (неделя 3) — заглушки

@router.callback(Callback.ADMIN_UPLOAD, handler="admin_upload")
async def admin_upload(callback: CallbackQuery) -> None:
    """Admin: upload списков."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): admin upload")


@router.message(lambda m: m.content_type == "document", handler="admin_upload_document")
async def admin_upload_document(message: Message) -> None:
    """Admin: жду файл."""
    await message.answer("ЗАГЛУШКА (неделя 3, Владимир): жду файл")


@router.callback(Callback.ADMIN_CREATE_SLOTS, handler="admin_create_slots")
async def admin_create_slots(callback: CallbackQuery) -> None:
    """Admin: create slots."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): admin create slots")


@router.callback(Callback.ADMIN_USERS, handler="admin_users")
async def admin_users(callback: CallbackQuery) -> None:
    """Admin: /admins."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): admin /admins")


# ================= ================

# TODO (Владимир): реализовать недели 3 здесь.