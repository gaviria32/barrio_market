from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.menu import get_main_menu_keyboard
from app.models.store import Store
from app.models.user import User

menu_router = Router(name="menu")


@menu_router.message(Command("menu", "cancelar"))
async def handle_menu_command(
    message: Message,
    state: FSMContext,
    current_user: User | None,
    current_store: Store | None,
) -> None:
    """Muestra el menú principal al usuario y limpia cualquier estado FSM pendiente."""
    await state.clear()
    if not current_user or not current_store:
        await message.answer(
            "Aún no tiene una tienda registrada. Por favor escriba /start para registrarla."
        )
        return

    await message.answer(
        f"📋 **Menú Principal - {current_store.name}**\n\n"
        "Seleccione la opción que desea gestionar:",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown",
    )


@menu_router.callback_query(F.data == "menu:main")
async def handle_return_to_main_menu(
    callback: CallbackQuery,
    state: FSMContext,
    current_user: User | None,
    current_store: Store | None,
) -> None:
    """Regresa al menú principal y limpia cualquier estado FSM."""
    await state.clear()
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    await callback.message.answer(
        f"📋 **Menú Principal - {current_store.name}**\n\n"
        "Seleccione la opción que desea gestionar:",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown",
    )
