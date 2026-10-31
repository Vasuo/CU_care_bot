from aiogram import Router

from . import common, student, specialist, admin

router = Router()
router.include_router(common.router)
router.include_router(student.router)
router.include_router(specialist.router)
router.include_router(admin.router)
