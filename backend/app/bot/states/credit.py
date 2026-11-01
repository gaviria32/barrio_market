from aiogram.fsm.state import State, StatesGroup


class CustomerCreateState(StatesGroup):
    """Estados para registrar un nuevo cliente."""
    waiting_name = State()
    waiting_document = State()
    waiting_phone = State()
    confirming = State()


class CustomerEditState(StatesGroup):
    """Estados para editar un cliente."""
    waiting_field = State()
    waiting_new_value = State()


class CustomerSearchState(StatesGroup):
    """Estados para buscar clientes."""
    waiting_query = State()


class DebtPaymentState(StatesGroup):
    """Estados para registrar un abono a una deuda."""
    selecting_debt = State()
    waiting_amount = State()
    waiting_payment_method = State()
    confirming = State()
