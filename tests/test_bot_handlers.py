from unittest.mock import AsyncMock, MagicMock
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import Chat, Message, User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.menu import handle_menu_command
from app.bot.handlers.start import handle_start, handle_store_name_input
from app.bot.states.onboarding import OnboardingState
from app.models.store import Store
from app.models.user import User


def create_mock_message(text: str, user_id: int = 12345) -> Message:
    message = MagicMock(spec=Message)
    message.text = text
    message.from_user = TgUser(id=user_id, is_bot=False, first_name="Don", last_name="Pepe")
    message.chat = Chat(id=user_id, type="private")
    message.answer = AsyncMock()
    return message


@pytest.mark.asyncio
async def test_bot_start_new_user_triggers_onboarding():
    message = create_mock_message("/start", user_id=999)
    storage = MemoryStorage()
    state = FSMContext(
        storage=storage,
        key=StorageKey(bot_id=1, chat_id=999, user_id=999),
    )

    await handle_start(
        message=message,
        state=state,
        current_user=None,
        current_store=None,
    )

    # Verifica que pide el nombre de la tienda y establece el estado
    assert await state.get_state() == OnboardingState.waiting_store_name.state
    message.answer.assert_called_once()
    assert "¿cómo se llama su tienda" in message.answer.call_args[0][0].lower()


@pytest.mark.asyncio
async def test_bot_onboarding_input_creates_store(db_session: AsyncSession):
    message = create_mock_message("Minimarket El Paraíso", user_id=888)
    storage = MemoryStorage()
    state = FSMContext(
        storage=storage,
        key=StorageKey(bot_id=1, chat_id=888, user_id=888),
    )
    await state.set_state(OnboardingState.waiting_store_name)

    await handle_store_name_input(
        message=message,
        state=state,
        session=db_session,
    )

    # Verifica que se limpió el estado y se confirmó la creación
    assert await state.get_state() is None
    message.answer.assert_called_once()
    assert "minimarket el paraíso" in message.answer.call_args[0][0].lower()


@pytest.mark.asyncio
async def test_bot_start_existing_user_shows_menu_directly():
    message = create_mock_message("/start", user_id=777)
    storage = MemoryStorage()
    state = FSMContext(
        storage=storage,
        key=StorageKey(bot_id=1, chat_id=777, user_id=777),
    )

    mock_store = Store(id=1, name="Tienda Doña Luz")
    mock_user = User(id=1, telegram_id=777, store_id=1)

    await handle_start(
        message=message,
        state=state,
        current_user=mock_user,
        current_store=mock_store,
    )

    # No debe cambiar de estado a onboarding
    assert await state.get_state() is None
    message.answer.assert_called_once()
    assert "tienda doña luz" in message.answer.call_args[0][0].lower()
    assert message.answer.call_args[1].get("reply_markup") is not None


@pytest.mark.asyncio
async def test_bot_menu_command_registered_user():
    message = create_mock_message("/menu", user_id=777)
    mock_store = Store(id=1, name="Tienda Doña Luz")
    mock_user = User(id=1, telegram_id=777, store_id=1)

    await handle_menu_command(
        message=message,
        current_user=mock_user,
        current_store=mock_store,
    )

    message.answer.assert_called_once()
    assert "menú principal" in message.answer.call_args[0][0].lower()
    assert message.answer.call_args[1].get("reply_markup") is not None
