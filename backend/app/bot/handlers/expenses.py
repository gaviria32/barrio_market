"""Manejadores conversacionales para el módulo de gastos del negocio."""

import logging
import uuid
from datetime import datetime
import pytz
from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.expenses import (
    get_expense_categories_keyboard,
    get_expense_detail_keyboard,
    get_expense_payment_method_keyboard,
    get_expense_review_keyboard,
    get_expense_skip_description_keyboard,
    get_expenses_list_keyboard,
    get_expenses_main_menu_keyboard,
)
from app.bot.keyboards.menu import get_main_menu_keyboard
from app.bot.states.expenses import ExpenseCreateState
from app.models.store import Store
from app.models.user import User
from app.services.expense_service import (
    ExpenseError,
    IdempotencyViolationError,
    create_expense,
    get_expense_by_id,
    get_expenses_summary,
    get_store_expenses,
)
from app.services.report_service import get_period_bounds
from app.utils.currency import format_cop, parse_cop_amount

logger = logging.getLogger(__name__)
BOGOTA_TZ = pytz.timezone("America/Bogota")

expenses_router = Router(name="expenses")


# =====================================================================
# 1. Menú Principal de Gastos y Consulta
# =====================================================================

@expenses_router.callback_query(F.data == "exp:menu")
@expenses_router.callback_query(F.data == "menu:expense")
@expenses_router.message(Command("gastos"))
@expenses_router.message(Command("gasto"))
async def handle_expenses_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Despliega el menú principal de gastos con el resumen de hoy."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    if not current_store or not message:
        return

    await state.clear()

    # Resumen de gastos del día de hoy
    start_utc, end_utc, _ = get_period_bounds("hoy")
    summary = await get_expenses_summary(session, current_store.id, start_date=start_utc, end_date=end_utc)

    text = (
        f"💸 **Gestión de Gastos - {current_store.name}**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Gastos de hoy:** `{format_cop(summary['total_amount'])}` ({summary['count']} registros)\n"
        f"  - En efectivo: `{format_cop(summary['by_payment_method']['efectivo'])}`\n"
        f"  - Por transferencia: `{format_cop(summary['by_payment_method']['transferencia'])}`\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        "Seleccione qué desea hacer:"
    )

    await message.answer(
        text,
        reply_markup=get_expenses_main_menu_keyboard(),
        parse_mode="Markdown",
    )


# =====================================================================
# 2. Registro Guiado de Nuevo Gasto
# =====================================================================

@expenses_router.callback_query(F.data == "exp:new")
async def handle_expense_create_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Inicia el registro solicitando el concepto del gasto."""
    await callback.answer()
    if not callback.message:
        return

    await state.clear()
    await state.set_state(ExpenseCreateState.waiting_concept)

    await callback.message.answer(
        "💸 **Registrar Nuevo Gasto**\n\n"
        "¿En qué se gastó el dinero? Ingrese un **concepto breve**\n"
        "(ejemplo: *Recibo de energía*, *Pago de arriendo*, *Bolsas plásticas*):",
        parse_mode="Markdown",
    )


@expenses_router.message(ExpenseCreateState.waiting_concept, F.text, ~F.text.startswith("/"))
async def handle_expense_concept_input(message: Message, state: FSMContext) -> None:
    """Valida el concepto y solicita la categoría."""
    clean_concept = message.text.strip()
    if len(clean_concept) < 2:
        await message.answer("El concepto debe tener al menos 2 caracteres. Ingréselo de nuevo:")
        return

    await state.update_data(expense_concept=clean_concept)
    await state.set_state(ExpenseCreateState.waiting_category)

    await message.answer(
        f"Concepto: **{clean_concept}**\n\n"
        "Seleccione la **categoría** que mejor describa este gasto:",
        reply_markup=get_expense_categories_keyboard(),
        parse_mode="Markdown",
    )


@expenses_router.callback_query(ExpenseCreateState.waiting_category, F.data.startswith("exp:cat:"))
async def handle_expense_category_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    """Guarda la categoría elegida y solicita el monto."""
    await callback.answer()
    if not callback.message:
        return

    category = callback.data.split(":")[2]
    await state.update_data(expense_category=category)
    await state.set_state(ExpenseCreateState.waiting_amount)

    data = await state.get_data()
    concept = data.get("expense_concept", "")

    await callback.message.answer(
        f"Concepto: **{concept}**\n"
        f"Categoría: **{category}**\n\n"
        "¿Cuánto dinero se pagó? Escriba el **valor en pesos colombianos**\n"
        "(ejemplo: *25000* o *25.000*):",
        parse_mode="Markdown",
    )


@expenses_router.message(ExpenseCreateState.waiting_amount, F.text, ~F.text.startswith("/"))
async def handle_expense_amount_input(message: Message, state: FSMContext) -> None:
    """Valida el valor monetario y solicita el medio de pago."""
    amount = parse_cop_amount(message.text)
    if not amount or amount <= 0:
        await message.answer(
            "Ingrese un valor válido en pesos colombianos mayor a cero (ejemplo: *15000* o *15.000*):"
        )
        return

    await state.update_data(expense_amount=amount)
    await state.set_state(ExpenseCreateState.waiting_payment_method)

    await message.answer(
        f"Valor a registrar: **`{format_cop(amount)}`**\n\n"
        "¿Por cuál medio pagó este dinero?",
        reply_markup=get_expense_payment_method_keyboard(),
        parse_mode="Markdown",
    )


@expenses_router.callback_query(ExpenseCreateState.waiting_payment_method, F.data.startswith("exp:pm:"))
async def handle_expense_payment_method_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    """Guarda el medio de pago y solicita una descripción o nota opcional."""
    await callback.answer()
    if not callback.message:
        return

    pm = callback.data.split(":")[2]
    await state.update_data(expense_payment_method=pm)
    await state.set_state(ExpenseCreateState.waiting_description)

    pm_label = "💵 Efectivo" if pm == "efectivo" else "📱 Transferencia"

    await callback.message.answer(
        f"Medio de pago: **{pm_label}**\n\n"
        "Si desea agregar una **descripción o nota adicional**\n"
        "(ejemplo: *Factura Enel #9842*, *Mes de octubre*), escríbala ahora.\n\n"
        "O presione **⏩ Omitir** si no tiene detalles adicionales:",
        reply_markup=get_expense_skip_description_keyboard(),
        parse_mode="Markdown",
    )


@expenses_router.callback_query(ExpenseCreateState.waiting_description, F.data == "exp:skip_desc")
async def handle_expense_skip_description(callback: CallbackQuery, state: FSMContext) -> None:
    """Omite la descripción y muestra la pantalla de revisión."""
    await callback.answer()
    if not callback.message:
        return

    await state.update_data(expense_description=None)
    await show_expense_review_screen(callback.message, state)


@expenses_router.message(ExpenseCreateState.waiting_description, F.text, ~F.text.startswith("/"))
async def handle_expense_description_input(message: Message, state: FSMContext) -> None:
    """Recibe la descripción y muestra la pantalla de revisión."""
    clean_desc = message.text.strip()
    await state.update_data(expense_description=clean_desc)
    await show_expense_review_screen(message, state)


async def show_expense_review_screen(target: Message, state: FSMContext) -> None:
    """Construye y envía la pantalla de revisión previa antes de confirmar el gasto."""
    data = await state.get_data()
    concept = data.get("expense_concept", "")
    category = data.get("expense_category", "")
    amount = data.get("expense_amount", 0)
    pm = data.get("expense_payment_method", "efectivo")
    desc = data.get("expense_description")

    action_token = uuid.uuid4().hex[:12]
    await state.update_data(action_token=action_token)
    await state.set_state(ExpenseCreateState.confirming)

    pm_label = "💵 Efectivo (sale de caja)" if pm == "efectivo" else "📱 Transferencia"
    now_str = datetime.now(BOGOTA_TZ).strftime("%d/%m/%Y %I:%M %p")

    lines = [
        "🧾 **Revisión de Gasto**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Concepto:** {concept}",
        f"• **Categoría:** {category}",
        f"• **Valor:** `{format_cop(amount)}`",
        f"• **Medio de pago:** {pm_label}",
        f"• **Fecha:** {now_str}",
    ]
    if desc:
        lines.append(f"• **Nota:** {desc}")
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append("¿Desea confirmar y registrar este gasto?")

    await target.answer(
        "\n".join(lines),
        reply_markup=get_expense_review_keyboard(action_token),
        parse_mode="Markdown",
    )


@expenses_router.callback_query(ExpenseCreateState.confirming, F.data.startswith("exp:ok:"))
async def handle_expense_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Ejecuta la creación atómica del gasto y salida de caja con idempotencia."""
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    data = await state.get_data()
    token = callback.data.split(":")[2]
    if data.get("action_token") != token:
        await callback.message.answer(
            "Esta confirmación ya no es válida o ya fue procesada.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    concept = data.get("expense_concept", "")
    category = data.get("expense_category", "")
    amount = data.get("expense_amount", 0)
    pm = data.get("expense_payment_method", "efectivo")
    desc = data.get("expense_description")
    idemp_key = f"exp:{current_store.id}:{token}"

    try:
        expense = await create_expense(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            concept=concept,
            category=category,
            amount=amount,
            payment_method=pm,
            description=desc,
            idempotency_key=idemp_key,
        )
    except IdempotencyViolationError:
        await callback.message.answer("⚠️ Este gasto ya fue procesado anteriormente.")
        await state.clear()
        return
    except ExpenseError as exc:
        await callback.message.answer(f"❌ Error al registrar el gasto: {exc}")
        await state.clear()
        return

    await state.clear()

    pm_label = "Efectivo" if expense.payment_method == "efectivo" else "Transferencia"
    success_text = (
        f"✅ **¡Gasto registrado con éxito!** 💸\n\n"
        f"• **Concepto:** {expense.concept}\n"
        f"• **Categoría:** {expense.category}\n"
        f"• **Valor pagado:** `{expense.formatted_amount}` ({pm_label})\n"
        f"• **Fecha:** {expense.formatted_datetime}\n\n"
        f"El dinero ha sido descontado de la caja correctamente."
    )

    await callback.message.answer(
        success_text,
        reply_markup=get_expenses_main_menu_keyboard(),
        parse_mode="Markdown",
    )


@expenses_router.callback_query(F.data == "exp:cancel")
async def handle_expense_cancel(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Cancela la operación actual de gasto."""
    await callback.answer("Operación cancelada")
    await state.clear()
    if callback.message and current_store:
        await callback.message.answer(
            "❌ Operación cancelada. No se registró ningún gasto.",
            reply_markup=get_expenses_main_menu_keyboard(),
        )


# =====================================================================
# 3. Consulta de Gastos Recientes y Detalle
# =====================================================================

@expenses_router.callback_query(F.data.startswith("exp:list:"))
async def handle_expenses_list(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra la lista paginada de gastos recientes."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    page = int(callback.data.split(":")[2])
    expenses = await get_store_expenses(session, current_store.id, limit=100)

    if not expenses:
        await callback.message.answer(
            "Aún no tiene gastos registrados en su tienda.",
            reply_markup=get_expenses_main_menu_keyboard(),
        )
        return

    await callback.message.answer(
        f"📋 **Gastos Recientes - {current_store.name}**\n"
        "Seleccione un gasto para ver el detalle completo:",
        reply_markup=get_expenses_list_keyboard(expenses, page=page),
        parse_mode="Markdown",
    )


@expenses_router.callback_query(F.data.startswith("exp:det:"))
async def handle_expense_detail(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra el detalle individual de un gasto."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    expense_id = int(callback.data.split(":")[2])
    expense = await get_expense_by_id(session, current_store.id, expense_id)

    if not expense:
        await callback.message.answer("Gasto no encontrado.")
        return

    pm_label = "💵 Efectivo" if expense.payment_method == "efectivo" else "📱 Transferencia"

    lines = [
        f"💸 **Detalle de Gasto #{expense.id}**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Concepto:** {expense.concept}",
        f"• **Categoría:** {expense.category}",
        f"• **Valor pagado:** `{expense.formatted_amount}`",
        f"• **Medio de pago:** {pm_label}",
        f"• **Fecha y hora:** {expense.formatted_datetime}",
        f"• **Estado:** {expense.status.capitalize()} ✅",
    ]
    if expense.description:
        lines.append(f"• **Nota:** {expense.description}")
    lines.append("━━━━━━━━━━━━━━━━━━━━")

    await callback.message.answer(
        "\n".join(lines),
        reply_markup=get_expense_detail_keyboard(),
        parse_mode="Markdown",
    )
