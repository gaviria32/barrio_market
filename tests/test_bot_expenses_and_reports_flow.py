"""Tests para los flujos conversacionales de Gastos e Informes en el Bot de Telegram (Fase 4)."""

from unittest.mock import AsyncMock, MagicMock
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import CallbackQuery, Chat, Message, User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.expenses import (
    handle_expense_amount_input,
    handle_expense_category_chosen,
    handle_expense_concept_input,
    handle_expense_confirm,
    handle_expense_create_start,
    handle_expense_detail,
    handle_expense_payment_method_chosen,
    handle_expense_skip_description,
    handle_expenses_list,
    handle_expenses_menu,
)
from app.bot.handlers.reports import (
    handle_reports_main_menu,
    handle_run_report,
    handle_select_report_period,
)
from app.bot.states.expenses import ExpenseCreateState
from app.services.expense_service import create_expense, get_store_expenses
from app.services.product_service import create_product
from app.services.sales_service import create_sale
from app.services.store_service import register_store_and_owner


def create_mock_message(text: str, user_id: int = 8201) -> Message:
    message = MagicMock(spec=Message)
    message.text = text
    message.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    message.chat = Chat(id=user_id, type="private")
    message.answer = AsyncMock()
    return message


def create_mock_callback(data: str, user_id: int = 8201) -> CallbackQuery:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = data
    callback.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    callback.message = create_mock_message("", user_id)
    callback.answer = AsyncMock()
    return callback


@pytest.mark.asyncio
async def test_bot_expense_registration_flow(db_session: AsyncSession):
    """
    Prueba el flujo conversacional guiado de registro de un gasto:
    1. Acceso al menú de gastos (/gastos).
    2. Clic en '➕ Registrar gasto'.
    3. Ingreso de concepto ("Recibo del Acueducto").
    4. Elección de categoría ("Servicios públicos").
    5. Ingreso de monto ("45.000").
    6. Selección de medio de pago ("efectivo").
    7. Omisión de descripción ("⏩ Omitir").
    8. Pantalla de revisión con confirmación.
    9. Comprobación de persistencia y respuesta de éxito.
    """
    store, user = await register_store_and_owner(db_session, 8201, "Tienda Don Ramón")

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=8201, user_id=8201))

    # 1. Menú de gastos
    cb_menu = create_mock_callback("menu:expense", user_id=8201)
    await handle_expenses_menu(cb_menu, db_session, store, state)
    cb_menu.message.answer.assert_called()
    assert "Gestión de Gastos" in cb_menu.message.answer.call_args[0][0]

    # 2. Iniciar registro de gasto
    cb_new = create_mock_callback("exp:new", user_id=8201)
    await handle_expense_create_start(cb_new, state)
    assert await state.get_state() == ExpenseCreateState.waiting_concept.state

    # 3. Ingresar concepto
    msg_concept = create_mock_message("Recibo del Acueducto", user_id=8201)
    await handle_expense_concept_input(msg_concept, state)
    assert await state.get_state() == ExpenseCreateState.waiting_category.state

    # 4. Elegir categoría
    cb_cat = create_mock_callback("exp:cat:Servicios públicos", user_id=8201)
    await handle_expense_category_chosen(cb_cat, state)
    assert await state.get_state() == ExpenseCreateState.waiting_amount.state

    # 5. Ingresar monto ($45.000)
    msg_amt = create_mock_message("45.000", user_id=8201)
    await handle_expense_amount_input(msg_amt, state)
    assert await state.get_state() == ExpenseCreateState.waiting_payment_method.state

    # 6. Elegir medio de pago: Efectivo
    cb_pm = create_mock_callback("exp:pm:efectivo", user_id=8201)
    await handle_expense_payment_method_chosen(cb_pm, state)
    assert await state.get_state() == ExpenseCreateState.waiting_description.state

    # 7. Omitir descripción
    cb_skip = create_mock_callback("exp:skip_desc", user_id=8201)
    await handle_expense_skip_description(cb_skip, state)
    assert await state.get_state() == ExpenseCreateState.confirming.state

    # Verificar datos en revisión
    data = await state.get_data()
    action_token = data["action_token"]
    review_text = cb_skip.message.answer.call_args[0][0]
    assert "Recibo del Acueducto" in review_text
    assert "Servicios públicos" in review_text
    assert "$ 45.000" in review_text

    # 8. Confirmar gasto
    cb_confirm = create_mock_callback(f"exp:ok:{action_token}", user_id=8201)
    await handle_expense_confirm(cb_confirm, db_session, user, store, state)
    assert await state.get_state() is None

    success_text = cb_confirm.message.answer.call_args[0][0]
    assert "registrado con éxito" in success_text.lower()
    assert "$ 45.000" in success_text

    # 9. Verificar en base de datos
    expenses = await get_store_expenses(db_session, store.id)
    assert len(expenses) == 1
    exp = expenses[0]
    assert exp.concept == "Recibo del Acueducto"
    assert exp.amount == 45000
    assert exp.payment_method == "efectivo"

    # 10. Consultar detalle del gasto
    cb_det = create_mock_callback(f"exp:det:{exp.id}", user_id=8201)
    await handle_expense_detail(cb_det, db_session, store)
    det_text = cb_det.message.answer.call_args[0][0]
    assert f"Detalle de Gasto #{exp.id}" in det_text
    assert "Recibo del Acueducto" in det_text


@pytest.mark.asyncio
async def test_bot_reports_conversational_flow(db_session: AsyncSession):
    """
    Prueba la navegación y visualización de los 3 informes en el bot:
    1. Acceso a /informes.
    2. Consulta del Resumen Financiero de Hoy.
    3. Consulta del Informe de Ventas de Hoy.
    4. Consulta del Informe de Gastos de Hoy.
    """
    store, user = await register_store_and_owner(db_session, 8202, "Supermercado Los Andes")

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=8202, user_id=8202))

    # Crear una venta y un gasto previos
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Leche Entera",
        category="Lácteos",
        presentation="1 L",
        cost=2500,
        price=3500,
        initial_stock=20,
        min_stock=3,
    )
    await create_sale(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        items=[{"product_id": prod.id, "quantity": 2}],
        payment_method="efectivo",
    )
    await create_expense(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        concept="Bolsas de leche",
        category="Compra de elementos",
        amount=5000,
        payment_method="efectivo",
    )

    # 1. Menú principal de informes
    cb_rep_menu = create_mock_callback("menu:report", user_id=8202)
    await handle_reports_main_menu(cb_rep_menu, store, state)
    assert "Informes y Reportes" in cb_rep_menu.message.answer.call_args[0][0]

    # 2. Selección de periodo para Resumen Financiero
    cb_type_fin = create_mock_callback("rep:type:financial", user_id=8202)
    await handle_select_report_period(cb_type_fin)
    assert "Resumen Financiero y Caja" in cb_type_fin.message.answer.call_args[0][0]

    # 3. Ejecutar Resumen Financiero de Hoy
    cb_run_fin = create_mock_callback("rep:run:financial:hoy", user_id=8202)
    await handle_run_report(cb_run_fin, db_session, store)
    fin_text = cb_run_fin.message.answer.call_args[0][0]
    assert "Resumen Financiero y Caja" in fin_text
    assert "VENTAS TOTALES DEL PERIODO" in fin_text
    assert "$ 7.000" in fin_text  # Venta de 2 leches a 3.500
    assert "$ 5.000" in fin_text  # Gasto bolsas
    assert "FLUJO DE CAJA NETO" in fin_text
    assert "$ 2.000" in fin_text  # 7000 - 5000

    # 4. Ejecutar Informe de Ventas de Hoy
    cb_run_sales = create_mock_callback("rep:run:sales:hoy", user_id=8202)
    await handle_run_report(cb_run_sales, db_session, store)
    sales_text = cb_run_sales.message.answer.call_args[0][0]
    assert "Informe de Ventas" in sales_text
    assert "$ 7.000" in sales_text
    assert "**Cantidad de ventas:** 1" in sales_text

    # 5. Ejecutar Informe de Gastos de Hoy
    cb_run_exp = create_mock_callback("rep:run:expenses:hoy", user_id=8202)
    await handle_run_report(cb_run_exp, db_session, store)
    exp_text = cb_run_exp.message.answer.call_args[0][0]
    assert "Informe de Gastos" in exp_text
    assert "$ 5.000" in exp_text
    assert "Compra de elementos" in exp_text
