from unittest.mock import AsyncMock, MagicMock
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import CallbackQuery, Chat, Message, User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.sales import (
    handle_cart_checkout,
    handle_payment_method_chosen,
    handle_quantity_input,
    handle_sale_confirm,
    handle_sale_product_search_input,
    handle_sale_product_selected,
    handle_sales_history,
    handle_start_sale,
    prompt_quantity_for_product,
)
from app.bot.states.sales import SaleCartState
from app.services.product_service import create_product
from app.services.store_service import register_store_and_owner


def create_mock_message(text: str, user_id: int = 6001) -> Message:
    message = MagicMock(spec=Message)
    message.text = text
    message.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    message.chat = Chat(id=user_id, type="private")
    message.answer = AsyncMock()
    return message


def create_mock_callback(data: str, user_id: int = 6001) -> CallbackQuery:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = data
    callback.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    callback.message = create_mock_message("", user_id)
    callback.answer = AsyncMock()
    return callback


@pytest.mark.asyncio
async def test_bot_sales_full_conversational_flow(db_session: AsyncSession):
    store, user = await register_store_and_owner(db_session, 6001, "Tienda Bot Ventas")

    # Crear producto en inventario
    prod, _ = await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Panela Redonda",
        category="Abarrotes",
        presentation="500 g",
        cost=1800,
        price=2500,
        initial_stock=20,
        min_stock=5,
    )

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=6001, user_id=6001))

    # 1. Iniciar venta desde el menú
    cb_start = create_mock_callback("menu:sale", user_id=6001)
    await handle_start_sale(cb_start, state, store)
    assert await state.get_state() == SaleCartState.waiting_product_search.state

    # 2. Buscar producto ("panela")
    msg_search = create_mock_message("panela", user_id=6001)
    await handle_sale_product_search_input(msg_search, db_session, store, state)
    assert await state.get_state() == SaleCartState.waiting_quantity.state

    # 3. Indicar cantidad (3 unidades)
    msg_qty = create_mock_message("3", user_id=6001)
    await handle_quantity_input(msg_qty, state)
    assert await state.get_state() == SaleCartState.cart_menu.state

    # 4. Continuar al pago (checkout)
    cb_checkout = create_mock_callback("cart:checkout", user_id=6001)
    await handle_cart_checkout(cb_checkout, state)
    assert await state.get_state() == SaleCartState.waiting_payment_method.state

    # 5. Elegir medio de pago: Efectivo
    cb_pay = create_mock_callback("pay:efectivo", user_id=6001)
    await handle_payment_method_chosen(cb_pay, db_session, store, state)
    assert await state.get_state() == SaleCartState.waiting_confirmation.state

    data = await state.get_data()
    action_token = data["action_token"]

    # 6. Confirmar venta
    cb_confirm = create_mock_callback(f"s:ok:{action_token}", user_id=6001)
    await handle_sale_confirm(cb_confirm, db_session, user, store, state)

    # Estado limpio tras venta exitosa
    assert await state.get_state() is None
    cb_confirm.message.answer.assert_called()
    confirm_text = cb_confirm.message.answer.call_args[0][0]
    assert "registrada con éxito" in confirm_text.lower()
    assert "#001" in confirm_text

    # 7. Consultar historial de hoy
    msg_hist = create_mock_message("/ventas", user_id=6001)
    await handle_sales_history(msg_hist, db_session, store)
    msg_hist.answer.assert_called_once()
    hist_text = msg_hist.answer.call_args[0][0]
    assert "7.500" in hist_text
    # El botón con el código #001 se encuentra en el teclado interactivo
    kwargs = msg_hist.answer.call_args.kwargs or (msg_hist.answer.call_args[1] if len(msg_hist.answer.call_args) > 1 else {})
    markup = kwargs.get("reply_markup")
    assert markup is not None
    button_texts = [btn.text for row in markup.inline_keyboard for btn in row]
    assert any("#001" in btn for btn in button_texts)


@pytest.mark.asyncio
async def test_bot_dispatcher_routing_sales_commands_and_cart_search(
    db_session: AsyncSession,
    monkeypatch,
):
    """
    Verifica que el Dispatcher completo enrute correctamente:
    1. /venta hacia sales_router (sin ser interceptado por inventory_router).
    2. Texto de producto (ej. 'panela') en estado waiting_product_search hacia el carrito.
    3. /ventas hacia el historial de ventas.
    """
    from datetime import datetime
    from aiogram.types import Update
    from app.bot.bot_instance import setup_bot_and_dispatcher
    from app.bot.handlers.start import start_router
    from app.bot.handlers.sales import sales_router
    from app.bot.handlers.credit import credit_router
    from app.bot.handlers.expenses import expenses_router
    from app.bot.handlers.reports import reports_router
    from app.bot.handlers.inventory import inventory_router
    from app.bot.handlers.menu import menu_router
    from tests.conftest import TestingSessionLocal

    tg_id = 7001
    store, user = await register_store_and_owner(db_session, tg_id, "Tienda Dispatcher Test")
    await create_product(
        session=db_session,
        store_id=store.id,
        user_id=user.id,
        name="Panela Pastilla",
        category="Abarrotes",
        presentation="500 g",
        cost=1500,
        price=2200,
        initial_stock=15,
        min_stock=3,
    )

    # Desasociar routers para evitar RuntimeError al crear nuevo Dispatcher en pruebas
    for r in [start_router, sales_router, credit_router, expenses_router, reports_router, inventory_router, menu_router]:
        r._parent_router = None

    monkeypatch.setattr("app.bot.middlewares.auth_middleware.AsyncSessionLocal", TestingSessionLocal)

    bot, dp = setup_bot_and_dispatcher()
    dp.fsm.storage = MemoryStorage()

    sent_messages = []

    async def fake_make_request(bot, method, timeout=None):
        sent_messages.append((method.__class__.__name__, getattr(method, "text", "")))
        return Message(
            message_id=99,
            date=datetime.now(),
            chat=Chat(id=tg_id, type="private"),
            text="ok",
        )

    bot.session.make_request = fake_make_request

    # 1. Enviar /venta (debe iniciar el flujo y quedar en waiting_product_search)
    up_venta = Update(
        update_id=101,
        message=Message(
            message_id=1,
            date=datetime.now(),
            chat=Chat(id=tg_id, type="private"),
            from_user=TgUser(id=tg_id, is_bot=False, first_name="Tendero"),
            text="/venta",
        ),
    )
    await dp.feed_update(bot, up_venta)

    state = FSMContext(
        storage=dp.fsm.storage,
        key=StorageKey(bot_id=bot.id, chat_id=tg_id, user_id=tg_id),
    )
    assert await state.get_state() == SaleCartState.waiting_product_search.state
    assert len(sent_messages) == 1
    assert "Registrar Venta" in sent_messages[0][1]

    # 2. Enviar texto del producto ('panela') mientras está en espera de búsqueda
    up_prod = Update(
        update_id=102,
        message=Message(
            message_id=2,
            date=datetime.now(),
            chat=Chat(id=tg_id, type="private"),
            from_user=TgUser(id=tg_id, is_bot=False, first_name="Tendero"),
            text="panela",
        ),
    )
    await dp.feed_update(bot, up_prod)

    # Debe haber avanzado a pedir la cantidad (coincidencia única)
    assert await state.get_state() == SaleCartState.waiting_quantity.state
    assert len(sent_messages) == 2
    assert "Panela Pastilla" in sent_messages[1][1]

    # 3. Limpiar estado y enviar /ventas (debe mostrar el resumen de hoy)
    await state.clear()
    up_ventas = Update(
        update_id=103,
        message=Message(
            message_id=3,
            date=datetime.now(),
            chat=Chat(id=tg_id, type="private"),
            from_user=TgUser(id=tg_id, is_bot=False, first_name="Tendero"),
            text="/ventas",
        ),
    )
    await dp.feed_update(bot, up_ventas)
    assert len(sent_messages) == 3
    assert "no ha registrado ventas hoy" in sent_messages[2][1].lower()

