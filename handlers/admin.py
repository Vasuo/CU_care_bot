"""
Админ handlers (Владимир — мои задачи).
Неделя 3 — ЗАГЛУШКИ, легко заменяются на реализацию.

TODO (Владимир): реализовать недели 3 здесь (specialist.py, admin.py).
"""

from __future__ import annotations

import aiogram
from aiogram.types import CallbackQuery, Message

from ..messenger.keyboards import Callback, keyboards


# ================= ================

@router.callback(Callback.ADMIN_UPLOAD, handler="admin_upload")
async def admin_upload(callback: CallbackQuery) -> None:
    """Admin: загрузить списки."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): admin upload")


@router.message(lambda m: m.content_type == "document", handler="admin_upload_document")
async def admin_upload_document(message: Message) -> None:
    """Admin: жду файл (admin:upload)."""
    await message.answer("ЗАГЛУШКА (неделя 3, Владимир): жду файл")


@router.callback(Callback.ADMIN_CREATE_SLOTS, handler="admin_create_slots")
async def admin_create_slots(callback: CallbackQuery) -> None:
    """Admin: создать слоты."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): admin create slots")


@router.callback(Callback.ADMIN_USERS, handler="admin_users")
async def admin_users(callback: CallbackQuery) -> None:
    """Admin: /admins."""
    await callback.answer("ЗАГЛУШКА (неделя 3, Владимир): admin /admins")


# ================= ================

# TODO (Владимир): реализовать недели 3.