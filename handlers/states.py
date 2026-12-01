from aiogram.fsm.state import State, StatesGroup


class student(StatesGroup):
    test = State()
    filters = State()
    comment = State()


class admin(StatesGroup):
    upload = State()
    bulk_create = State()
    report_period = State()


class specialist(StatesGroup):
    slot_form = State()
    delete_confirm = State()
