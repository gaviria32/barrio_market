import logging
import uuid
from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.credit import (
    get_abono_review_keyboard,
    get_credit_main_menu_keyboard,
    get_customer_detail_keyboard,
    get_customer_menu_keyboard,
    get_customers_list_keyboard,
    get_debt_detail_keyboard,
    get_payment_method_for_abono_keyboard,
    get_pending_debts_keyboard,
    get_skip_keyboard,
)
from app.bot.keyboards.menu import get_main_menu_keyboard
from app.bot.states.credit import (
    CustomerCreateState,
    CustomerEditState,
    CustomerSearchState,
    DebtPaymentState,
)
from app.models.store import Store
from app.models.user import User
from app.services.credit_service import (
    DebtAlreadyPaidError,
    DebtCancelledError,
    DebtNotFoundError,
    IdempotencyViolationError,
    InvalidPaymentAmountError,
    PaymentExceedsBalanceError,
    get_customer_debts,
    get_debt_payments_history,
    get_receivable_by_id,
    get_store_debt_summary,
    get_store_pending_debts,
    register_payment,
)
from app.services.customer_service import (
    CustomerError,
    CustomerHasFinancialHistoryError,
    CustomerNotFoundError,
    DuplicateCustomerError,
    create_customer,
    deactivate_customer,
    delete_customer,
    get_customer_by_id,
    get_customer_financial_summary,
    search_customers,
    update_customer,
)
from app.utils.currency import format_cop, parse_cop_amount

logger = logging.getLogger(__name__)

credit_router = Router(name="credit")


# =====================================================================
# 1. Menús Principales de Fiados y Clientes
# =====================================================================

@credit_router.callback_query(F.data == "d:menu")
@credit_router.callback_query(F.data == "menu:credit")
@credit_router.message(Command("fiados"))
async def handle_credit_main_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Muestra el panel general de cartera y fiados de la tienda."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    if not current_store or not message:
        return

    await state.clear()
    summary = await get_store_debt_summary(session, current_store.id)

    text = (
        f"📒 **Gestión de Fiados y Cartera - {current_store.name}**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Cartera por cobrar:** `{format_cop(summary['saldo_total_pendiente'])}`\n"
        f"• **Deudas pendientes:** {summary['deudas_pendientes_count']}\n"
        f"• **Total recaudado:** `{format_cop(summary['total_recaudado'])}`\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        "Seleccione la opción que desea gestionar:"
    )

    await message.answer(
        text,
        reply_markup=get_credit_main_menu_keyboard(),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data == "c:menu")
@credit_router.message(Command("clientes"))
async def handle_customer_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Muestra el menú de administración de clientes."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    if not current_store or not message:
        return

    await state.clear()
    customers = await search_customers(session, current_store.id, active_only=True, limit=500)

    text = (
        f"👥 **Administración de Clientes - {current_store.name}**\n\n"
        f"• Total clientes activos: **{len(customers)}**\n\n"
        "Seleccione qué desea hacer:"
    )

    await message.answer(
        text,
        reply_markup=get_customer_menu_keyboard(),
        parse_mode="Markdown",
    )


# =====================================================================
# 2. Flujo de Registro de Nuevos Clientes
# =====================================================================

@credit_router.callback_query(F.data == "c:new")
async def handle_customer_create_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Inicia el registro de un nuevo cliente solicitando el nombre."""
    await callback.answer()
    if not callback.message:
        return

    await state.clear()
    await state.set_state(CustomerCreateState.waiting_name)

    await callback.message.answer(
        "👤 **Registrar Nuevo Cliente**\n\n"
        "Escriba el **nombre completo** del cliente\n"
        "(ejemplo: *Don Jaime Pérez*, *Doña Martha*):",
        parse_mode="Markdown",
    )


@credit_router.message(CustomerCreateState.waiting_name, F.text, ~F.text.startswith("/"))
async def handle_customer_name_input(message: Message, state: FSMContext) -> None:
    """Valida el nombre y solicita la cédula opcional."""
    clean_name = message.text.strip()
    if len(clean_name) < 2:
        await message.answer("El nombre debe tener al menos 2 letras. Escríbalo de nuevo:")
        return

    await state.update_data(customer_name=clean_name)
    await state.set_state(CustomerCreateState.waiting_document)

    await message.answer(
        f"Nombre: **{clean_name}**\n\n"
        "Escriba el número de **Cédula de Ciudadanía (C.C.)** del cliente,\n"
        "o presione **⏩ Omitir** si no la tiene en este momento:",
        reply_markup=get_skip_keyboard("c:skip_doc"),
        parse_mode="Markdown",
    )


@credit_router.callback_query(CustomerCreateState.waiting_document, F.data == "c:skip_doc")
async def handle_customer_skip_doc(callback: CallbackQuery, state: FSMContext) -> None:
    """Omite el ingreso de la cédula y solicita el teléfono."""
    await callback.answer()
    if not callback.message:
        return

    await state.update_data(customer_doc=None)
    await state.set_state(CustomerCreateState.waiting_phone)

    await callback.message.answer(
        "Cédula omitida.\n\n"
        "Escriba el **número de teléfono o celular** del cliente,\n"
        "o presione **⏩ Omitir** para finalizar:",
        reply_markup=get_skip_keyboard("c:skip_phone"),
        parse_mode="Markdown",
    )


@credit_router.message(CustomerCreateState.waiting_document, F.text, ~F.text.startswith("/"))
async def handle_customer_doc_input(message: Message, state: FSMContext) -> None:
    """Recibe la cédula y solicita el teléfono."""
    clean_doc = message.text.strip()
    await state.update_data(customer_doc=clean_doc)
    await state.set_state(CustomerCreateState.waiting_phone)

    await message.answer(
        f"Cédula: **{clean_doc}**\n\n"
        "Escriba el **número de teléfono o celular** del cliente,\n"
        "o presione **⏩ Omitir** para finalizar:",
        reply_markup=get_skip_keyboard("c:skip_phone"),
        parse_mode="Markdown",
    )


@credit_router.callback_query(CustomerCreateState.waiting_phone, F.data == "c:skip_phone")
async def handle_customer_skip_phone(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Omite el teléfono y crea el cliente en base de datos."""
    await callback.answer()
    if not callback.message or not current_store:
        return

    await state.update_data(customer_phone=None)
    await finalize_customer_creation(callback.message, session, current_store, state)


@credit_router.message(CustomerCreateState.waiting_phone, F.text, ~F.text.startswith("/"))
async def handle_customer_phone_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Recibe el teléfono y crea el cliente en base de datos."""
    if not current_store or not message.text:
        return

    clean_phone = message.text.strip()
    await state.update_data(customer_phone=clean_phone)
    await finalize_customer_creation(message, session, current_store, state)


async def finalize_customer_creation(
    target: Message,
    session: AsyncSession,
    store: Store,
    state: FSMContext,
) -> None:
    """Persiste el cliente y muestra confirmación."""
    data = await state.get_data()
    name = data.get("customer_name", "").strip()
    doc = data.get("customer_doc")
    phone = data.get("customer_phone")

    try:
        customer = await create_customer(
            session=session,
            store_id=store.id,
            name=name,
            document_id=doc,
            phone=phone,
        )
    except DuplicateCustomerError as dce:
        await target.answer(f"⚠️ **No se pudo registrar:**\n\n{dce}", parse_mode="Markdown")
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al crear cliente: %s", exc, exc_info=True)
        await target.answer("Ocurrió un error al guardar el cliente. Por favor intente de nuevo.")
        await state.clear()
        return

    await state.clear()
    doc_str = f"• Cédula: `{customer.document_id}`\n" if customer.document_id else ""
    phone_str = f"• Teléfono: `{customer.phone}`\n" if customer.phone else ""

    text = (
        f"✅ **¡Cliente registrado con éxito!** 🎉\n\n"
        f"• Nombre: **{customer.name}**\n"
        f"{doc_str}"
        f"{phone_str}"
        f"Ya puede registrar fiados a nombre de este cliente."
    )

    buttons = [
        [
            InlineKeyboardButton(text="👤 Ver detalle", callback_data=f"c:v:{customer.id}"),
            InlineKeyboardButton(text="👥 Lista de clientes", callback_data="c:list:0"),
        ],
        [
            InlineKeyboardButton(text="🏠 Menú Fiados", callback_data="d:menu"),
        ],
    ]

    await target.answer(
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


# =====================================================================
# 3. Lista, Búsqueda y Detalle de Clientes
# =====================================================================

@credit_router.callback_query(F.data.startswith("c:list:"))
async def handle_customer_list(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra la lista paginada de clientes activos."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    page = int(callback.data.split(":")[2]) if len(callback.data.split(":")) > 2 else 0
    customers = await search_customers(session, current_store.id, active_only=True, limit=200)

    if not customers:
        await callback.message.answer(
            "Aún no tiene clientes registrados. Presione **➕ Nuevo cliente** para comenzar.",
            reply_markup=get_customer_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    await callback.message.answer(
        f"👥 **Clientes Registrados - {current_store.name}**\n"
        "Seleccione un cliente para ver su saldo o editarlo:",
        reply_markup=get_customers_list_keyboard(customers, page=page),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data.startswith("c:v:"))
async def handle_customer_detail(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra la ficha técnica y saldo del cliente."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    customer_id = int(callback.data.split(":")[2])
    summary = await get_customer_financial_summary(session, current_store.id, customer_id)
    customer = summary["customer"]

    status_str = "🟢 Activo" if customer.is_active else "🔴 Inactivo"
    doc_str = customer.document_id if customer.document_id else "No registrada"
    phone_str = customer.phone if customer.phone else "No registrado"

    text = (
        f"👤 **Ficha del Cliente: {customer.name}**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Estado:** {status_str}\n"
        f"• **Cédula (C.C.):** {doc_str}\n"
        f"• **Teléfono:** {phone_str}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 **Estado Financiero:**\n"
        f"• **Deuda total histórica:** `{format_cop(summary['total_deuda_original'])}`\n"
        f"• **Total abonado:** `{format_cop(summary['total_abonado'])}`\n"
        f"• **Saldo pendiente actual:** `{format_cop(summary['saldo_pendiente'])}`\n"
        f"• **Fiados sin pagar:** {summary['deudas_pendientes_count']}\n"
        f"━━━━━━━━━━━━━━━━━━━━"
    )

    await callback.message.answer(
        text,
        reply_markup=get_customer_detail_keyboard(customer.id, is_active=customer.is_active),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data.startswith("c:debts:"))
async def handle_customer_debts_view(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra todas las deudas de un cliente."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    customer_id = int(callback.data.split(":")[2])
    customer = await get_customer_by_id(session, current_store.id, customer_id)
    if not customer:
        await callback.message.answer("Cliente no encontrado.")
        return

    debts = await get_customer_debts(session, current_store.id, customer_id)
    if not debts:
        await callback.message.answer(
            f"El cliente **{customer.name}** no tiene deudas registradas.",
            parse_mode="Markdown",
        )
        return

    lines = [
        f"📋 **Deudas de {customer.name}**\n━━━━━━━━━━━━━━━━━━━━"
    ]
    for d in debts:
        sale_code = d.sale.invoice_code if d.sale else f"Deuda #{d.id}"
        lines.append(
            f"• **{sale_code}** ({d.formatted_datetime})\n"
            f"  Original: `{format_cop(d.amount)}` | Abonado: `{format_cop(d.paid_amount)}`\n"
            f"  Saldo pendiente: **`{format_cop(d.pending_balance)}`** ({d.status.capitalize()})"
        )
    lines.append("━━━━━━━━━━━━━━━━━━━━")

    buttons = [
        [InlineKeyboardButton(text="🔙 Volver al cliente", callback_data=f"c:v:{customer_id}")],
    ]

    await callback.message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data.startswith("c:deact:"))
async def handle_customer_deactivate(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Desactiva un cliente."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    customer_id = int(callback.data.split(":")[2])
    customer = await deactivate_customer(session, current_store.id, customer_id)

    await callback.message.answer(
        f"🚫 El cliente **{customer.name}** ha sido desactivado.\n"
        "No aparecerá en la selección de nuevas ventas a crédito, pero su historial se conserva intacto.",
        reply_markup=get_customer_menu_keyboard(),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data == "c:search")
async def handle_customer_search_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    """Solicita el término de búsqueda de cliente."""
    await callback.answer()
    if not callback.message:
        return

    await state.set_state(CustomerSearchState.waiting_query)
    await callback.message.answer(
        "🔍 **Buscar Cliente**\n\n"
        "Escriba el nombre o número de cédula del cliente que desea buscar:",
        parse_mode="Markdown",
    )


@credit_router.message(CustomerSearchState.waiting_query, F.text, ~F.text.startswith("/"))
async def handle_customer_search_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Busca clientes por nombre o cédula."""
    if not current_store or not message.text:
        return

    term = message.text.strip()
    customers = await search_customers(session, current_store.id, query_text=term, active_only=False)
    await state.clear()

    if not customers:
        await message.answer(
            f"No encontré clientes con el término **'{term}'**.",
            reply_markup=get_customer_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    await message.answer(
        f"🔍 Encontré {len(customers)} cliente(s) para **'{term}'**:\n"
        "Seleccione uno para ver su detalle:",
        reply_markup=get_customers_list_keyboard(customers, page=0),
        parse_mode="Markdown",
    )


# =====================================================================
# 4. Consulta de Deudas Pendientes de la Tienda
# =====================================================================

@credit_router.callback_query(F.data.startswith("d:list:"))
async def handle_debts_list(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Lista las deudas pendientes de cobro."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    page = int(callback.data.split(":")[2]) if len(callback.data.split(":")) > 2 else 0
    debts = await get_store_pending_debts(session, current_store.id, limit=200)

    if not debts:
        await callback.message.answer(
            "🎉 **¡Excelente! No tiene deudas pendientes por cobrar.**\n"
            "Todos sus clientes se encuentran al día.",
            reply_markup=get_credit_main_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    await callback.message.answer(
        f"📋 **Deudas Pendientes de Cobro - {current_store.name}**\n"
        "Seleccione una deuda para ver su detalle o registrar un abono:",
        reply_markup=get_pending_debts_keyboard(debts, page=page),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data.startswith("d:v:"))
async def handle_debt_detail(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra el detalle completo de una deuda."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    receivable_id = int(callback.data.split(":")[2])
    receivable = await get_receivable_by_id(session, current_store.id, receivable_id)
    if not receivable:
        await callback.message.answer("Deuda no encontrada.")
        return

    sale_code = receivable.sale.invoice_code if receivable.sale else f"Deuda #{receivable.id}"
    cust_name = receivable.customer.display_name if receivable.customer else "Cliente"
    status_str = "Pendiente ⏳" if receivable.status == "pendiente" else ("Pagada ✅" if receivable.status == "pagada" else "Anulada 🚫")

    lines = [
        f"📌 **Detalle de Fiado {sale_code}**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Cliente:** 👤 {cust_name}",
        f"• **Fecha venta:** {receivable.formatted_datetime}",
        f"• **Estado:** {status_str}",
        f"• **Valor original:** `{format_cop(receivable.amount)}`",
        f"• **Abonado hasta hoy:** `{format_cop(receivable.paid_amount)}`",
        f"• **SALDO PENDIENTE:** `{format_cop(receivable.pending_balance)}`",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    can_pay = receivable.status == "pendiente" and receivable.pending_balance > 0
    await callback.message.answer(
        "\n".join(lines),
        reply_markup=get_debt_detail_keyboard(receivable.id, can_pay=can_pay),
        parse_mode="Markdown",
    )


# =====================================================================
# 5. Registro de Abonos a Deudas
# =====================================================================

@credit_router.callback_query(F.data == "d:pay_sel")
async def handle_abono_select_debt(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Permite elegir a cuál deuda se desea realizar el abono."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    debts = await get_store_pending_debts(session, current_store.id, limit=200)
    if not debts:
        await callback.message.answer(
            "No tiene deudas pendientes a las cuales abonar.",
            reply_markup=get_credit_main_menu_keyboard(),
        )
        return

    await state.clear()
    await callback.message.answer(
        "💵 **Registrar Abono**\n\n"
        "Seleccione la deuda a la que el cliente va a abonar:",
        reply_markup=get_pending_debts_keyboard(debts, page=0),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data.startswith("d:pay:"))
async def handle_start_abono_for_debt(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Inicia el abono sobre una deuda específica."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    receivable_id = int(callback.data.split(":")[2])
    receivable = await get_receivable_by_id(session, current_store.id, receivable_id)
    if not receivable or receivable.status != "pendiente" or receivable.pending_balance <= 0:
        await callback.message.answer("Esta deuda no admite más abonos.")
        return

    await state.clear()
    await state.update_data(
        abono_receivable_id=receivable.id,
        abono_pending_balance=receivable.pending_balance,
        abono_customer_name=receivable.customer.display_name if receivable.customer else "Cliente",
    )
    await state.set_state(DebtPaymentState.waiting_amount)

    balance_fmt = format_cop(receivable.pending_balance)
    cust_name = receivable.customer.display_name if receivable.customer else "Cliente"

    buttons = [
        [
            InlineKeyboardButton(
                text=f"💯 Pagar total ({balance_fmt})",
                callback_data=f"ab:amt:{receivable.pending_balance}",
            )
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data="ab:cancel"),
        ],
    ]

    await callback.message.answer(
        f"💵 **Registrar Abono**\n\n"
        f"• Cliente: **{cust_name}**\n"
        f"• Saldo pendiente: **`{balance_fmt}`**\n\n"
        "Escriba el valor que le están entregando (ejemplo: *10000* o *10.000*)\n"
        f"o presione el botón para registrar el pago completo:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


@credit_router.callback_query(DebtPaymentState.waiting_amount, F.data.startswith("ab:amt:"))
async def handle_abono_amount_button(callback: CallbackQuery, state: FSMContext) -> None:
    """Acepta el pago total desde el botón rápido."""
    await callback.answer()
    if not callback.message:
        return

    amount = int(callback.data.split(":")[2])
    await state.update_data(abono_amount=amount)
    await state.set_state(DebtPaymentState.waiting_payment_method)

    await callback.message.answer(
        f"Valor a abonar: **`{format_cop(amount)}`**\n\n"
        "¿Por cuál medio recibió este dinero?",
        reply_markup=get_payment_method_for_abono_keyboard(),
        parse_mode="Markdown",
    )


@credit_router.message(DebtPaymentState.waiting_amount, F.text, ~F.text.startswith("/"))
async def handle_abono_amount_input(message: Message, state: FSMContext) -> None:
    """Valida el monto escrito por el usuario."""
    amount = parse_cop_amount(message.text)
    if not amount or amount <= 0:
        await message.answer("Ingrese un valor válido en pesos colombianos (ejemplo: *5000* o *5.000*):")
        return

    data = await state.get_data()
    pending = data.get("abono_pending_balance", 0)

    if amount > pending:
        await message.answer(
            f"⚠️ El valor ingresado (`{format_cop(amount)}`) supera el saldo pendiente (`{format_cop(pending)}`).\n\n"
            f"Ingrese un valor menor o igual a **{format_cop(pending)}**:",
            parse_mode="Markdown",
        )
        return

    await state.update_data(abono_amount=amount)
    await state.set_state(DebtPaymentState.waiting_payment_method)

    await message.answer(
        f"Valor a abonar: **`{format_cop(amount)}`**\n\n"
        "¿Por cuál medio recibió este dinero?",
        reply_markup=get_payment_method_for_abono_keyboard(),
        parse_mode="Markdown",
    )


@credit_router.callback_query(DebtPaymentState.waiting_payment_method, F.data.startswith("ab:pm:"))
async def handle_abono_method_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    """Pantalla de revisión antes de confirmar el abono."""
    await callback.answer()
    if not callback.message:
        return

    method = callback.data.split(":")[2]
    data = await state.get_data()
    amount = data.get("abono_amount", 0)
    pending = data.get("abono_pending_balance", 0)
    cust_name = data.get("abono_customer_name", "Cliente")

    new_balance = pending - amount
    action_token = uuid.uuid4().hex[:12]
    await state.update_data(abono_method=method, action_token=action_token)
    await state.set_state(DebtPaymentState.confirming)

    pm_label = "💵 Efectivo" if method == "efectivo" else "📱 Transferencia"

    lines = [
        "🧾 **Confirmación de Abono**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Cliente:** 👤 {cust_name}",
        f"• **Saldo actual:** `{format_cop(pending)}`",
        f"• **Valor a abonar:** `{format_cop(amount)}`",
        f"• **Medio de pago:** {pm_label}",
        f"• **Nuevo saldo restante:** `{format_cop(new_balance)}`",
    ]
    if new_balance == 0:
        lines.append("🎉 *¡La deuda quedará completamente saldada!*")
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append("¿Desea confirmar y registrar este ingreso de dinero?")

    await callback.message.answer(
        "\n".join(lines),
        reply_markup=get_abono_review_keyboard(action_token),
        parse_mode="Markdown",
    )


@credit_router.callback_query(DebtPaymentState.confirming, F.data.startswith("ab:ok:"))
async def handle_abono_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Ejecuta el abono transaccional con bloqueo de deuda."""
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

    receivable_id = data.get("abono_receivable_id")
    amount = data.get("abono_amount", 0)
    method = data.get("abono_method", "efectivo")
    idemp_key = f"pay:{current_store.id}:{token}"

    try:
        payment, updated_rec, new_bal = await register_payment(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            receivable_id=receivable_id,
            amount=amount,
            payment_method=method,
            idempotency_key=idemp_key,
        )
    except (PaymentExceedsBalanceError, InvalidPaymentAmountError) as err:
        await callback.message.answer(f"⚠️ {err}")
        await state.clear()
        return
    except (DebtAlreadyPaidError, DebtCancelledError, DebtNotFoundError) as err:
        await callback.message.answer(f"⚠️ {err}")
        await state.clear()
        return
    except IdempotencyViolationError:
        await callback.message.answer("Este abono ya fue registrado previamente.")
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al registrar abono: %s", exc, exc_info=True)
        await callback.message.answer("Ocurrió un error al registrar el abono. Por favor intente de nuevo.")
        await state.clear()
        return

    await state.clear()
    pm_label = "Efectivo" if method == "efectivo" else "Transferencia"
    finish_note = "🎉 **¡Deuda pagada en su totalidad!**" if new_bal == 0 else f"• Saldo restante por cobrar: `{format_cop(new_bal)}`"

    text = (
        f"✅ **¡Abono registrado con éxito!** 🎉\n\n"
        f"• Cliente: **{updated_rec.customer.name}**\n"
        f"• Valor recibido: `{format_cop(payment.amount)}` ({pm_label})\n"
        f"{finish_note}\n\n"
        "El dinero ha ingresado a la caja y el estado de la deuda fue actualizado."
    )

    buttons = [
        [
            InlineKeyboardButton(text="📌 Ver deuda", callback_data=f"d:v:{updated_rec.id}"),
            InlineKeyboardButton(text="💵 Registrar otro abono", callback_data="d:pay_sel"),
        ],
        [
            InlineKeyboardButton(text="🏠 Menú Fiados", callback_data="d:menu"),
        ],
    ]

    await callback.message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


@credit_router.callback_query(F.data == "ab:cancel")
@credit_router.callback_query(F.data == "c:cancel")
async def handle_credit_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    """Cancela cualquier operación en curso y vuelve al menú de fiados."""
    await callback.answer("Operación cancelada")
    await state.clear()
    if callback.message:
        await callback.message.answer(
            "Operación cancelada sin guardar cambios.",
            reply_markup=get_credit_main_menu_keyboard(),
        )


# =====================================================================
# 6. Historial de Abonos de una Deuda
# =====================================================================

@credit_router.callback_query(F.data.startswith("d:hist:"))
async def handle_debt_payments_history_view(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra el historial detallado de abonos de una deuda."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    receivable_id = int(callback.data.split(":")[2])
    receivable = await get_receivable_by_id(session, current_store.id, receivable_id)
    if not receivable:
        await callback.message.answer("Deuda no encontrada.")
        return

    payments = await get_debt_payments_history(session, current_store.id, receivable_id)
    sale_code = receivable.sale.invoice_code if receivable.sale else f"#{receivable.id}"

    if not payments:
        await callback.message.answer(
            f"La deuda **{sale_code}** aún no tiene abonos registrados.\n"
            f"Saldo pendiente: **`{format_cop(receivable.pending_balance)}`**",
            reply_markup=get_debt_detail_keyboard(receivable.id, can_pay=True),
            parse_mode="Markdown",
        )
        return

    lines = [
        f"📜 **Historial de Abonos: {sale_code}**",
        f"Cliente: **{receivable.customer.display_name}**",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    accumulated = 0
    for idx, p in enumerate(payments, 1):
        accumulated += p.amount
        rem = max(0, receivable.amount - accumulated)
        pm_str = "Efe" if p.payment_method == "efectivo" else "Transf"
        lines.append(
            f"{idx}. {p.formatted_datetime} · `{format_cop(p.amount)}` ({pm_str})\n"
            f"   Saldo posterior: `{format_cop(rem)}`"
        )

    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"• **Valor original deuda:** `{format_cop(receivable.amount)}`")
    lines.append(f"• **Total abonado:** `{format_cop(accumulated)}`")
    lines.append(f"• **Saldo restante:** `{format_cop(receivable.pending_balance)}`")

    buttons = [
        [InlineKeyboardButton(text="🔙 Volver a la deuda", callback_data=f"d:v:{receivable.id}")],
    ]

    await callback.message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )
