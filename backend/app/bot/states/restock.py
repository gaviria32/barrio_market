from aiogram.fsm.state import State, StatesGroup


class RestockOrderState(StatesGroup):
    """Estados para modificar cantidades en la orden de reabastecimiento."""
    waiting_edit_item_qty = State()

