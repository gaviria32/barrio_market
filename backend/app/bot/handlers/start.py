from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menu import get_main_menu_keyboard
from app.bot.states.onboarding import OnboardingState
from app.models.store import Store
from app.models.user import User
from app.services.store_service import register_store_and_owner

start_router = Router(name="start")


@start_router.message(CommandStart())
async def handle_start(
    message: Message,
    state: FSMContext,
    current_user: User | None,
    current_store: Store | None,
) -> None:
    """Maneja el comando /start asegurando que una cuenta solo tenga UNA tienda."""
    if current_user and current_store:
        # Usuario ya registrado previamente
        await state.clear()
        await message.answer(
            f"¡Hola! Qué gusto tenerlo de vuelta en **{current_store.name}**. 👋\n\n"
            "¿Qué desea gestionar hoy?",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    # Usuario nuevo: iniciar onboarding preguntando el nombre del negocio
    await state.set_state(OnboardingState.waiting_store_name)
    await message.answer(
        "¡Bienvenido a **BarrioMarket**! 👋🏪\n\n"
        "Su asistente para llevar las ventas, el inventario y las cuentas claras "
        "de su negocio sin complicaciones.\n\n"
        "Para comenzar, cuénteme: **¿cómo se llama su tienda o negocio?**",
        parse_mode="Markdown",
    )


@start_router.message(OnboardingState.waiting_store_name, F.text)
async def handle_store_name_input(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
) -> None:
    """Procesa el nombre de la tienda y vincula al usuario como propietario."""
    store_name = message.text.strip()
    if len(store_name) < 2:
        await message.answer(
            "Por favor ingrese un nombre válido para su tienda (mínimo 2 letras):"
        )
        return

    if not message.from_user:
        await message.answer("Error al identificar su cuenta de Telegram.")
        return

    store, user = await register_store_and_owner(
        session=session,
        telegram_id=message.from_user.id,
        store_name=store_name,
    )

    await state.clear()
    await message.answer(
        f"¡Listo! Registramos su tienda **{store.name}** con éxito. 🎉\n\n"
        "Ya puede registrar sus ventas, fiados, gastos y controlar su inventario.\n\n"
        "¿Qué desea hacer primero?",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown",
    )
