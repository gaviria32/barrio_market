from aiogram.fsm.state import State, StatesGroup


class SaleCartState(StatesGroup):
    waiting_product_search = State()
    waiting_quantity = State()
    handling_stock_insufficient = State()
    cart_menu = State()
    cart_edit_item = State()
    waiting_new_quantity = State()
    waiting_payment_method = State()
    waiting_customer_selection = State()
    waiting_new_customer_name = State()
    waiting_confirmation = State()


class BatchSaleVisionState(StatesGroup):
    waiting_missing_quantities = State() # pending
    waiting_confirmation = State()


class SaleCancelState(StatesGroup):
    waiting_reason = State()
    waiting_confirmation = State()
