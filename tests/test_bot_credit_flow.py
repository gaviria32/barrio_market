"""Tests para los flujos conversacionales de Fiados, Clientes y Abonos en el Bot de Telegram."""

from unittest.mock import AsyncMock, MagicMock
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import CallbackQuery, Chat, Message, User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.credit import (
    handle_abono_amount_button,
    handle_abono_amount_input,
    handle_abono_confirm,
    handle_abono_method_chosen,
    handle_credit_main_menu,
    handle_customer_create_start,
    handle_customer_doc_input,
    handle_customer_menu,
    handle_customer_name_input,
    handle_customer_phone_input,
    handle_customer_skip_doc,
    handle_customer_skip_phone,
    handle_debt_detail,
    handle_start_abono_for_debt,
)
from app.bot.handlers.sales import (
    handle_cart_checkout,
    handle_payment_method_chosen,
    handle_quantity_input,
    handle_sale_confirm,
    handle_sale_customer_selected,
    handle_sale_product_search_input,
    handle_start_sale,
)
from app.bot.states.credit import CustomerCreateState, DebtPaymentState
from app.bot.states.sales import SaleCartState
from app.services.credit_service import get_store_pending_debts
from app.services.customer_service import search_customers
from app.services.product_service import create_product
from app.services.store_service import register_store_and_owner


def create_mock_message(text: str, user_id: int = 7001) -> Message:
    message = MagicMock(spec=Message)
    message.text = text
    message.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    message.chat = Chat(id=user_id, type="private")
    message.answer = AsyncMock()
    return message


def create_mock_callback(data: str, user_id: int = 7001) -> CallbackQuery:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = data
    callback.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    callback.message = create_mock_message("", user_id)
    callback.answer = AsyncMock()
    return callback


@pytest.mark.asyncio
async def test_bot_customer_registration_flow(db_session: AsyncSession):
    """Prueba el registro conversacional de un cliente con cédula omitida y teléfono ingresado."""
    store, user = await register_store_and_owner(db_session, 7001, "Tienda Don Chepe")

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=7001, user_id=7001))

    # 1. Menú de clientes
    cb_menu = create_mock_callback("c:menu", user_id=7001)
    await handle_customer_menu(cb_menu, db_session, store, state)
    cb_menu.message.answer.assert_called()
    assert "Administración de Clientes" in cb_menu.message.answer.call_args[0][0]

    # 2. Iniciar registro de nuevo cliente
    cb_new = create_mock_callback("c:new", user_id=7001)
    await handle_customer_create_start(cb_new, state)
    assert await state.get_state() == CustomerCreateState.waiting_name.state

    # 3. Ingresar nombre
    msg_name = create_mock_message("Doña Martha Lucía", user_id=7001)
    await handle_customer_name_input(msg_name, state)
    assert await state.get_state() == CustomerCreateState.waiting_document.state

    # 4. Omitir cédula
    cb_skip_doc = create_mock_callback("c:skip_doc", user_id=7001)
    await handle_customer_skip_doc(cb_skip_doc, state)
    assert await state.get_state() == CustomerCreateState.waiting_phone.state

    # 5. Ingresar teléfono
    msg_phone = create_mock_message("3109876543", user_id=7001)
    await handle_customer_phone_input(msg_phone, db_session, store, state)

    # Estado limpio y cliente creado
    assert await state.get_state() is None
    msg_phone.answer.assert_called()
    success_text = msg_phone.answer.call_args[0][0]
    assert "registrado con éxito" in success_text.lower()
    assert "Doña Martha Lucía" in success_text

    # Verificar en base de datos
    customers = await search_customers(db_session, store.id, query_text="Martha")
    assert len(customers) == 1
    assert customers[0].phone == "3109876543"
    assert customers[0].document_id is None


@pytest.mark.asyncio
async def test_bot_fiado_sale_and_abono_full_flow(db_session: AsyncSession):
    """Prueba el flujo completo:
    1. Venta fiada a un cliente.
    2. Consulta de fiados en el bot.
    3. Registro de abono parcial.
    4. Registro de abono total que liquida la deuda.
    """
    store, user = await register_store_and_owner(db_session, 7002, "Supermercado San Jorge")

    # Crear producto en inventario
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Café Sello Rojo",
        category="Abarrotes",
        presentation="500 g",
        cost=8000,
        price=12000,
        initial_stock=10,
        min_stock=2,
    )

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=7002, user_id=7002))

    # Registrar un cliente previamente
    cb_new = create_mock_callback("c:new", user_id=7002)
    await handle_customer_create_start(cb_new, state)
    msg_name = create_mock_message("Carlos Vecino", user_id=7002)
    await handle_customer_name_input(msg_name, state)
    cb_skip_doc = create_mock_callback("c:skip_doc", user_id=7002)
    await handle_customer_skip_doc(cb_skip_doc, state)
    cb_skip_phone = create_mock_callback("c:skip_phone", user_id=7002)
    await handle_customer_skip_phone(cb_skip_phone, db_session, store, state)

    customers = await search_customers(db_session, store.id, query_text="Carlos")
    assert len(customers) == 1
    customer = customers[0]

    # --- FLUJO DE VENTA FIADA ---
    # 1. Iniciar venta
    cb_start = create_mock_callback("menu:sale", user_id=7002)
    await handle_start_sale(cb_start, state, store)

    # 2. Buscar producto
    msg_search = create_mock_message("café", user_id=7002)
    await handle_sale_product_search_input(msg_search, db_session, store, state)

    # 3. Cantidad: 2 unidades ($24.000)
    msg_qty = create_mock_message("2", user_id=7002)
    await handle_quantity_input(msg_qty, state)

    # 4. Ir a pagar
    cb_checkout = create_mock_callback("cart:checkout", user_id=7002)
    await handle_cart_checkout(cb_checkout, state)

    # 5. Seleccionar fiado
    cb_pay_fiado = create_mock_callback("pay:fiado", user_id=7002)
    await handle_payment_method_chosen(cb_pay_fiado, db_session, store, state)
    assert await state.get_state() == SaleCartState.waiting_customer_selection.state

    # 6. Seleccionar cliente Carlos Vecino
    cb_cust_sel = create_mock_callback(f"sale_cust:pick:{customer.id}", user_id=7002)
    await handle_sale_customer_selected(cb_cust_sel, db_session, store, state)
    assert await state.get_state() == SaleCartState.waiting_confirmation.state

    cart_data = await state.get_data()
    action_token = cart_data["action_token"]

    # 7. Confirmar venta fiada
    cb_confirm = create_mock_callback(f"s:ok:{action_token}", user_id=7002)
    await handle_sale_confirm(cb_confirm, db_session, user, store, state)
    assert await state.get_state() is None

    confirm_text = cb_confirm.message.answer.call_args[0][0]
    assert "registrada con éxito" in confirm_text.lower()
    assert "fiado" in confirm_text.lower()
    assert "Carlos Vecino" in confirm_text

    # Verificar que existe la deuda pendiente
    pending_debts = await get_store_pending_debts(db_session, store.id)
    assert len(pending_debts) == 1
    debt = pending_debts[0]
    assert debt.amount == 24000
    assert debt.pending_balance == 24000
    assert debt.status == "pendiente"

    # --- CONSULTA DE FIADOS EN MENÚ ---
    cb_fiados = create_mock_callback("menu:credit", user_id=7002)
    await handle_credit_main_menu(cb_fiados, db_session, store, state)
    summary_text = cb_fiados.message.answer.call_args[0][0]
    assert "$ 24.000" in summary_text
    assert "**Deudas pendientes:** 1" in summary_text

    # --- REGISTRO DE ABONO PARCIAL ($10.000) ---
    # Iniciar abono sobre la deuda
    cb_abono = create_mock_callback(f"d:pay:{debt.id}", user_id=7002)
    await handle_start_abono_for_debt(cb_abono, db_session, store, state)
    assert await state.get_state() == DebtPaymentState.waiting_amount.state

    # Escribir monto 10000
    msg_amt = create_mock_message("10.000", user_id=7002)
    await handle_abono_amount_input(msg_amt, state)
    assert await state.get_state() == DebtPaymentState.waiting_payment_method.state

    # Elegir efectivo
    cb_method = create_mock_callback("ab:pm:efectivo", user_id=7002)
    await handle_abono_method_chosen(cb_method, state)
    assert await state.get_state() == DebtPaymentState.confirming.state

    abono_data = await state.get_data()
    abono_token = abono_data["action_token"]

    # Confirmar abono
    cb_ab_confirm = create_mock_callback(f"ab:ok:{abono_token}", user_id=7002)
    await handle_abono_confirm(cb_ab_confirm, db_session, user, store, state)
    assert await state.get_state() is None

    ab_res_text = cb_ab_confirm.message.answer.call_args[0][0]
    assert "registrado con éxito" in ab_res_text.lower()
    assert "$ 10.000" in ab_res_text
    assert "$ 14.000" in ab_res_text  # Saldo restante

    # --- REGISTRO DE ABONO TOTAL VÍA BOTÓN RÁPIDO ($14.000) ---
    cb_abono_2 = create_mock_callback(f"d:pay:{debt.id}", user_id=7002)
    await handle_start_abono_for_debt(cb_abono_2, db_session, store, state)
    assert await state.get_state() == DebtPaymentState.waiting_amount.state

    # Clic en botón "Pagar total"
    cb_pay_full = create_mock_callback("ab:amt:14000", user_id=7002)
    await handle_abono_amount_button(cb_pay_full, state)
    assert await state.get_state() == DebtPaymentState.waiting_payment_method.state

    # Elegir transferencia
    cb_method_trans = create_mock_callback("ab:pm:transferencia", user_id=7002)
    await handle_abono_method_chosen(cb_method_trans, state)
    assert await state.get_state() == DebtPaymentState.confirming.state

    abono_data_2 = await state.get_data()
    abono_token_2 = abono_data_2["action_token"]

    cb_ab_confirm_2 = create_mock_callback(f"ab:ok:{abono_token_2}", user_id=7002)
    await handle_abono_confirm(cb_ab_confirm_2, db_session, user, store, state)
    assert await state.get_state() is None

    final_res_text = cb_ab_confirm_2.message.answer.call_args[0][0]
    assert "deuda pagada en su totalidad" in final_res_text.lower()

    # Comprobar que ya no hay deudas pendientes
    active_debts = await get_store_pending_debts(db_session, store.id)
    assert len(active_debts) == 0
