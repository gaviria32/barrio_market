from unittest.mock import AsyncMock, MagicMock
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import CallbackQuery, Chat, Message, User as TgUser
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.inventory import (
    handle_create_cost_input,
    handle_create_initial_stock_input,
    handle_create_min_stock_input,
    handle_create_name_input,
    handle_create_presentation_button,
    handle_create_price_input,
    handle_create_product_confirm,
    handle_create_product_start,
    handle_inventory_menu,
    handle_movement_confirm,
    handle_movement_quantity_input,
    handle_movement_reason_input,
    handle_movement_type_chosen,
    proceed_to_presentation,
)
from app.bot.states.inventory import InventoryMovementState, ProductCreateState
from app.models.product import Product
from app.models.store import Store
from app.models.user import User
from app.services.product_service import get_product_by_id
from app.services.store_service import register_store_and_owner


def create_mock_message(text: str, user_id: int = 12345) -> Message:
    message = MagicMock(spec=Message)
    message.text = text
    message.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    message.chat = Chat(id=user_id, type="private")
    message.answer = AsyncMock()
    return message


def create_mock_callback(data: str, user_id: int = 12345) -> CallbackQuery:
    callback = MagicMock(spec=CallbackQuery)
    callback.data = data
    callback.from_user = TgUser(id=user_id, is_bot=False, first_name="Tendero")
    callback.message = create_mock_message("", user_id)
    callback.answer = AsyncMock()
    return callback


@pytest.mark.asyncio
async def test_bot_inventory_menu_navigation(db_session: AsyncSession):
    store, user = await register_store_and_owner(db_session, 3001, "Tienda Test Menu")
    callback = create_mock_callback("menu:inv", user_id=3001)
    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=3001, user_id=3001))

    await handle_inventory_menu(
        event=callback,
        session=db_session,
        current_user=user,
        current_store=store,
        state=state,
    )

    callback.answer.assert_called_once()
    callback.message.answer.assert_called_once()
    assert "gestión de inventario" in callback.message.answer.call_args[0][0].lower()


@pytest.mark.asyncio
async def test_bot_create_product_full_flow(db_session: AsyncSession):
    store, user = await register_store_and_owner(db_session, 3002, "Tienda Don Carlos")
    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=3002, user_id=3002))

    # 1. Iniciar creación
    cb_start = create_mock_callback("inv:create", user_id=3002)
    await handle_create_product_start(cb_start, state)
    assert await state.get_state() == ProductCreateState.waiting_name.state

    # 2. Ingresar nombre
    msg_name = create_mock_message("Lentejas La Sevillana", user_id=3002)
    await handle_create_name_input(msg_name, state)
    assert await state.get_state() == ProductCreateState.waiting_category.state

    # 3. Elegir categoría (ej. Abarrotes)
    await proceed_to_presentation(msg_name, state, "Abarrotes")
    assert await state.get_state() == ProductCreateState.waiting_presentation.state

    # 4. Elegir presentación (ej. 500 g)
    cb_pres = create_mock_callback("pres:500 g", user_id=3002)
    await handle_create_presentation_button(cb_pres, state)
    assert await state.get_state() == ProductCreateState.waiting_cost.state

    # 5. Ingresar costo compra (ej. $ 2.200)
    msg_cost = create_mock_message("$ 2.200", user_id=3002)
    await handle_create_cost_input(msg_cost, state)
    assert await state.get_state() == ProductCreateState.waiting_price.state

    # 6. Ingresar precio venta (ej. 3000)
    msg_price = create_mock_message("3000", user_id=3002)
    await handle_create_price_input(msg_price, state)
    assert await state.get_state() == ProductCreateState.waiting_initial_stock.state

    # 7. Ingresar stock inicial (ej. 25)
    msg_stock = create_mock_message("25", user_id=3002)
    await handle_create_initial_stock_input(msg_stock, state)
    assert await state.get_state() == ProductCreateState.waiting_min_stock.state

    # 8. Ingresar stock mínimo (ej. 5) -> Pasa a confirmación
    msg_min = create_mock_message("5", user_id=3002)
    await handle_create_min_stock_input(msg_min, state)
    assert await state.get_state() == ProductCreateState.waiting_confirmation.state

    # Obtener token de acción del estado
    data = await state.get_data()
    action_token = data["action_token"]

    # 9. Confirmar creación
    cb_confirm = create_mock_callback(f"c:p:ok:{action_token}", user_id=3002)
    await handle_create_product_confirm(
        callback=cb_confirm,
        session=db_session,
        current_user=user,
        current_store=store,
        state=state,
    )

    # Estado limpio y producto persistido en BD
    assert await state.get_state() is None
    cb_confirm.message.answer.assert_called()

    # Verificar en base de datos
    prods = await db_session.execute(
        select(Product).where(Product.store_id == store.id, Product.name == "Lentejas La Sevillana")
    )
    created_prod = prods.scalar_one_or_none()
    assert created_prod is not None
    assert created_prod.current_stock == 25
    assert created_prod.price == 3000
