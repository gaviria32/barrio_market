from aiogram.fsm.state import State, StatesGroup


class OnboardingState(StatesGroup):
    waiting_store_name = State()
