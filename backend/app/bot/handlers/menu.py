from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.menu import get_main_menu_keyboard
from app.models.store import Store
from app.models.user import User

menu_router = Router(name="menu")


@menu_router.message(Command("menu"))
async def handle_menu_command(
    message: Message,
    current_user: User | None,
    current_store: Store | None,
) -> None:
    """Muestra el menú principal al usuario."""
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


@menu_router.callback_query(F.data.startswith("menu:"))
async def handle_menu_callbacks(
    callback: CallbackQuery,
    current_user: User | None,
    current_store: Store | None,
) -> None:
    """Maneja las pulsaciones de los botones del menú principal."""
    # Siempre responder la callback query para remover el spinner de Telegram
    await callback.answer()

    if not current_user or not current_store:
        if callback.message:
            await callback.message.answer(
                "Por favor escriba /start para registrar su tienda primero."
            )
        return

    action = callback.data.split(":")[1] if callback.data else ""

    messages = {
        "sale": "🛒 **Módulo de Ventas:** Se implementará en la Fase 2.",
        "inv": "📦 **Módulo de Inventario:** Se implementará en la Fase 1.",
        "credit": "📒 **Módulo de Fiados:** Se implementará en la Fase 3.",
        "expense": "💸 **Módulo de Gastos:** Se implementará en la Fase 4.",
        "report": "📊 **Módulo de Informes:** Se implementará en la Fase 4.",
    }

    response_text = messages.get(action, "Opción seleccionada.")
    if callback.message:
        await callback.message.answer(response_text, parse_mode="Markdown")
