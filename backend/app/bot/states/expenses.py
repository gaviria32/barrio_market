from aiogram.fsm.state import State, StatesGroup


class ExpenseCreateState(StatesGroup):
    """Estados conversacionales para el registro de un nuevo gasto."""
    waiting_concept = State()
    waiting_category = State()
    waiting_amount = State()
    waiting_payment_method = State()
    waiting_description = State()
    confirming = State()
