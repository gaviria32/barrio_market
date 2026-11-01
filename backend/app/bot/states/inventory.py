from aiogram.fsm.state import State, StatesGroup


class ProductCreateState(StatesGroup):
    waiting_name = State()
    waiting_category = State()
    waiting_presentation = State()
    waiting_cost = State()
    waiting_price = State()
    waiting_initial_stock = State()
    waiting_min_stock = State()
    waiting_confirmation = State()


class ProductEditState(StatesGroup):
    waiting_field_choice = State()
    waiting_new_value = State()
    waiting_confirmation = State()


class InventoryMovementState(StatesGroup):
    waiting_type = State()
    waiting_quantity = State()
    waiting_reason = State()
    waiting_confirmation = State()


class ProductSearchState(StatesGroup):
    waiting_query = State()
