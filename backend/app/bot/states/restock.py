from aiogram.fsm.state import State, StatesGroup


class RestockOrderState(StatesGroup):
    """Estados para solicitar y modificar cantidades en la orden de reabastecimiento."""
    waiting_products = State()
    waiting_edit_item_qty = State()

