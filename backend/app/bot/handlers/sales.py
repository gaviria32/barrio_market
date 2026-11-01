from datetime import datetime
import logging
import uuid
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menu import get_main_menu_keyboard
from app.bot.keyboards.sales import (
    get_cancel_sale_confirm_keyboard,
    get_cart_edit_keyboard,
    get_cart_keyboard,
    get_payment_methods_keyboard,
    get_sale_customer_picker_keyboard,
    get_sale_detail_keyboard,
    get_sale_review_keyboard,
    get_sales_history_keyboard,
    get_stock_insufficient_keyboard,
)
from app.bot.states.sales import SaleCancelState, SaleCartState
from app.models.product import Product
from app.models.sale import Sale
from app.models.store import Store
from app.models.user import User
from app.services.customer_service import (
    DuplicateCustomerError,
    create_customer,
    get_customer_by_id as get_customer_by_id_srv,
    search_customers,
)
from app.services.product_service import get_product_by_id, search_products
from app.services.sales_service import (
    IdempotencyViolationError,
    InsufficientStockSaleError,
    SaleAlreadyCancelledError,
    SaleError,
    SaleNotFoundError,
    cancel_sale,
    create_sale,
    get_sale_by_id,
    get_today_sales_summary,
)
from app.utils.currency import format_cop
from app.utils.text import extract_product_search_term

logger = logging.getLogger(__name__)

sales_router = Router(name="sales")


# =====================================================================
# 1. Inicio del Flujo de Venta y Búsqueda de Productos
# =====================================================================

@sales_router.callback_query(F.data == "menu:sale")
@sales_router.message(Command("venta"))
async def handle_start_sale(
    event: Message | CallbackQuery,
    state: FSMContext,
    current_store: Store | None,
) -> None:
    """Inicia el registro de una venta y solicita el primer producto."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    if not current_store or not message:
        return

    await state.clear()
    await state.update_data(cart=[])
    await state.set_state(SaleCartState.waiting_product_search)

    await message.answer(
        "🛒 **Registrar Venta**\n\n"
        "Escriba el **nombre del producto** que desea vender\n"
        "(ejemplo: *arroz*, *leche*, *aceite*):",
        parse_mode="Markdown",
    )


@sales_router.callback_query(F.data == "cart:add_more")
async def handle_add_more_products(callback: CallbackQuery, state: FSMContext) -> None:
    """Solicita otro producto para agregar al carrito actual."""
    await callback.answer()
    await state.set_state(SaleCartState.waiting_product_search)
    if callback.message:
        await callback.message.answer(
            "➕ Escriba el nombre del siguiente producto que desea agregar:",
            parse_mode="Markdown",
        )


@sales_router.message(SaleCartState.waiting_product_search, F.text, ~F.text.startswith("/"))
async def handle_sale_product_search_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Busca productos activos para vender."""
    if not current_store or not message.text:
        return

    term = extract_product_search_term(message.text)
    if not term:
        term = message.text.strip()

    products = await search_products(session, current_store.id, query_text=term)

    if not products:
        await message.answer(
            f"No encontré productos activos con el nombre **'{term}'**.\n\n"
            "Verifique cómo lo escribió o escriba otro nombre:",
            parse_mode="Markdown",
        )
        return

    # Si hay una única coincidencia, pasar directamente a pedir cantidad
    if len(products) == 1:
        await prompt_quantity_for_product(message, state, products[0])
        return

    # Si hay múltiples productos (ej. Arroz 1 kg y Arroz 500 g), mostrarlos en botones inline
    buttons = []
    for p in products[:8]:
        status_icon = "🟢" if p.current_stock > p.min_stock else ("🟡" if p.current_stock > 0 else "🔴 Agotado")
        label = f"{p.name} ({p.presentation}) · {format_cop(p.price)} · {p.current_stock} disp."
        if len(label) > 42:
            label = label[:39] + "..."
        buttons.append([
            InlineKeyboardButton(text=f"{status_icon} {label}", callback_data=f"sel_p:{p.id}")
        ])

    buttons.append([
        InlineKeyboardButton(text="❌ Cancelar venta", callback_data="cart:cancel_sale")
    ])

    await message.answer(
        f"Encontré {len(products)} coincidencias para **'{term}'**:\n"
        "Seleccione la presentación deseada:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


@sales_router.callback_query(SaleCartState.waiting_product_search, F.data.startswith("sel_p:"))
async def handle_sale_product_selected(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Procesa el producto seleccionado desde los botones inline."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    product_id = int(callback.data.split(":")[1])
    product = await get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("Producto no disponible.")
        return

    await prompt_quantity_for_product(callback.message, state, product)


async def prompt_quantity_for_product(target: Message, state: FSMContext, product: Product) -> None:
    """Verifica si hay stock y pide la cantidad deseada."""
    if product.current_stock <= 0:
        await target.answer(
            f"❌ El producto **{product.name} ({product.presentation})** está **agotado** (0 unidades disponibles).\n\n"
            "Escriba otro producto para continuar:",
            parse_mode="Markdown",
        )
        await state.set_state(SaleCartState.waiting_product_search)
        return

    await state.update_data(
        selected_product_id=product.id,
        selected_product_name=product.name,
        selected_product_pres=product.presentation,
        selected_product_price=product.price,
        selected_product_stock=product.current_stock,
    )
    await state.set_state(SaleCartState.waiting_quantity)

    await target.answer(
        f"📦 **{product.name} ({product.presentation})**\n"
        f"• Precio de venta: `{format_cop(product.price)}`\n"
        f"• Existencias disponibles: `{product.current_stock}` unidades\n\n"
        "¿Cuántas unidades desea vender? (Ingrese un número entero, ej. *2*):",
        parse_mode="Markdown",
    )


# =====================================================================
# 2. Cantidad, Validación de Stock y Carrito
# =====================================================================

@sales_router.message(SaleCartState.waiting_quantity, F.text, ~F.text.startswith("/"))
async def handle_quantity_input(
    message: Message,
    state: FSMContext,
) -> None:
    """Valida la cantidad y el stock disponible."""
    raw = message.text.strip().replace(" ", "")

    # Validar entero mayor a cero
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer(
            "Por favor ingrese un número entero mayor a cero (ejemplo: *1*, *3*):",
            parse_mode="Markdown",
        )
        return

    qty = int(raw)
    data = await state.get_data()
    avail = data["selected_product_stock"]
    p_id = data["selected_product_id"]
    p_name = f"{data['selected_product_name']} ({data['selected_product_pres']})"

    # Si la cantidad solicitada supera las existencias disponibles
    if qty > avail:
        await state.update_data(pending_requested_qty=qty)
        await state.set_state(SaleCartState.handling_stock_insufficient)

        await message.answer(
            f"⚠️ **Stock insuficiente**\n\n"
            f"Usted pidió **{qty}** unidades de **{p_name}**, pero solo tiene **{avail}** disponibles en inventario.\n\n"
            "¿Qué desea hacer?",
            reply_markup=get_stock_insufficient_keyboard(p_id, avail),
            parse_mode="Markdown",
        )
        return

    await add_item_to_cart_and_show(message, state, p_id, qty)


@sales_router.callback_query(SaleCartState.handling_stock_insufficient, F.data.startswith("c:avail:"))
async def handle_add_available_stock(callback: CallbackQuery, state: FSMContext) -> None:
    """Opción 1: Agregar las unidades que están disponibles."""
    await callback.answer()
    if not callback.message:
        return

    parts = callback.data.split(":")
    product_id = int(parts[2])
    available_qty = int(parts[3])

    await add_item_to_cart_and_show(callback.message, state, product_id, available_qty)


@sales_router.callback_query(SaleCartState.handling_stock_insufficient, F.data.startswith("c:adj:"))
async def handle_adjust_inventory_shortcut(callback: CallbackQuery, state: FSMContext) -> None:
    """Opción 2: Ajustar inventario."""
    await callback.answer()
    await state.clear()
    if callback.message:
        await callback.message.answer(
            "Para ajustar existencias, por favor ingrese a **📦 Consultar inventario** en el menú principal "
            "y seleccione **🔄 Movimiento de stock** sobre el producto.\n\n"
            "Podrá volver a registrar la venta una vez ajustado el stock.",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )


@sales_router.callback_query(SaleCartState.handling_stock_insufficient, F.data == "cart:cancel_item")
async def handle_cancel_item_selection(callback: CallbackQuery, state: FSMContext) -> None:
    """Opción 3: Cancelar este producto y volver al carrito o pedir otro."""
    await callback.answer("Producto descartado")
    if not callback.message:
        return

    data = await state.get_data()
    cart = data.get("cart", [])
    if cart:
        await show_cart_screen(callback.message, state)
    else:
        await state.set_state(SaleCartState.waiting_product_search)
        await callback.message.answer("Escriba el nombre de otro producto que desee vender:")


async def add_item_to_cart_and_show(target: Message, state: FSMContext, product_id: int, quantity: int) -> None:
    """Agrega o suma un producto al carrito en memoria FSM y muestra la pantalla del carrito."""
    data = await state.get_data()
    cart = data.get("cart", [])

    unit_price = data["selected_product_price"]
    name = data["selected_product_name"]
    pres = data["selected_product_pres"]

    # Verificar si el producto ya estaba en el carrito para sumar la cantidad
    found = False
    for item in cart:
        if item["product_id"] == product_id:
            item["quantity"] += quantity
            item["subtotal"] = item["quantity"] * unit_price
            found = True
            break

    if not found:
        cart.append({
            "product_id": product_id,
            "name": name,
            "presentation": pres,
            "unit_price": unit_price,
            "quantity": quantity,
            "subtotal": quantity * unit_price,
        })

    await state.update_data(cart=cart)
    await show_cart_screen(target, state)


async def show_cart_screen(target: Message, state: FSMContext) -> None:
    """Muestra los productos agregados al carrito, total y opciones."""
    data = await state.get_data()
    cart = data.get("cart", [])

    if not cart:
        await target.answer("El carrito está vacío. ¿Qué producto desea vender?")
        await state.set_state(SaleCartState.waiting_product_search)
        return

    total = sum(it["subtotal"] for it in cart)

    lines = ["🛒 **Carrito de Venta**\n━━━━━━━━━━━━━━━━━━━━"]
    for idx, it in enumerate(cart, 1):
        lines.append(
            f"{idx}. **{it['name']} ({it['presentation']})**\n"
            f"   {it['quantity']} x {format_cop(it['unit_price'])} = `{format_cop(it['subtotal'])}`"
        )
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"**Total acumulado:** `{format_cop(total)}`")

    await state.set_state(SaleCartState.cart_menu)
    await target.answer(
        "\n".join(lines),
        reply_markup=get_cart_keyboard(),
        parse_mode="Markdown",
    )


# =====================================================================
# 3. Modificación del Carrito (Editar cantidades y eliminar)
# =====================================================================

@sales_router.callback_query(F.data == "cart:view")
async def handle_cart_view_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if callback.message:
        await show_cart_screen(callback.message, state)


@sales_router.callback_query(F.data == "cart:edit")
async def handle_cart_edit_menu(callback: CallbackQuery, state: FSMContext) -> None:
    """Muestra lista de items en el carrito para editar o quitar."""
    await callback.answer()
    if not callback.message:
        return

    data = await state.get_data()
    cart = data.get("cart", [])

    if not cart:
        await callback.message.answer("El carrito está vacío.")
        await state.clear()
        return

    await state.set_state(SaleCartState.cart_edit_item)
    await callback.message.answer(
        "✏️ **Modificar Carrito**\n\nSeleccione el producto que desea cambiar o quitar:",
        reply_markup=get_cart_edit_keyboard(cart),
        parse_mode="Markdown",
    )


@sales_router.callback_query(F.data.startswith("ce:del:"))
async def handle_cart_remove_item(callback: CallbackQuery, state: FSMContext) -> None:
    """Elimina un producto del carrito."""
    await callback.answer("Producto eliminado")
    if not callback.message:
        return

    product_id = int(callback.data.split(":")[2])
    data = await state.get_data()
    cart = [it for it in data.get("cart", []) if it["product_id"] != product_id]

    await state.update_data(cart=cart)
    if cart:
        await show_cart_screen(callback.message, state)
    else:
        await callback.message.answer(
            "Ha vaciado el carrito. Escriba el nombre de un producto para iniciar una nueva venta:",
            parse_mode="Markdown",
        )
        await state.set_state(SaleCartState.waiting_product_search)


@sales_router.callback_query(F.data.startswith("ce:qty:"))
async def handle_cart_change_qty_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    """Pide la nueva cantidad para un producto del carrito."""
    await callback.answer()
    if not callback.message:
        return

    product_id = int(callback.data.split(":")[2])
    await state.update_data(editing_product_id=product_id)
    await state.set_state(SaleCartState.waiting_new_quantity)

    await callback.message.answer(
        "Ingrese la **nueva cantidad** de unidades para este producto (ejemplo: *3*):",
        parse_mode="Markdown",
    )


@sales_router.message(SaleCartState.waiting_new_quantity, F.text, ~F.text.startswith("/"))
async def handle_cart_new_qty_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Aplica la nueva cantidad al item del carrito."""
    raw = message.text.strip().replace(" ", "")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Ingrese un número entero mayor a cero:")
        return

    new_qty = int(raw)
    data = await state.get_data()
    p_id = data.get("editing_product_id")

    if current_store:
        prod = await get_product_by_id(session, current_store.id, p_id)
        if prod and new_qty > prod.current_stock:
            await message.answer(
                f"⚠️ No hay suficientes existencias. Stock disponible: **{prod.current_stock}** unidades.\n"
                "Ingrese una cantidad menor o igual:",
                parse_mode="Markdown",
            )
            return

    cart = data.get("cart", [])
    for it in cart:
        if it["product_id"] == p_id:
            it["quantity"] = new_qty
            it["subtotal"] = new_qty * it["unit_price"]
            break

    await state.update_data(cart=cart)
    await show_cart_screen(message, state)


@sales_router.callback_query(F.data == "cart:cancel_sale")
async def handle_cart_cancel_sale(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Cancela la venta completa y descarta el carrito."""
    await callback.answer("Venta cancelada")
    await state.clear()
    if callback.message and current_store:
        await callback.message.answer(
            f"❌ Venta cancelada. No se realizó ningún cobro ni descuento de inventario.\n\n"
            f"📋 **{current_store.name}**\n¿Qué desea gestionar ahora?",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )


# =====================================================================
# 4. Cobro, Revisión y Confirmación
# =====================================================================

@sales_router.callback_query(F.data == "cart:checkout")
async def handle_cart_checkout(callback: CallbackQuery, state: FSMContext) -> None:
    """Paso hacia el pago: Selección estricta entre Efectivo y Transferencia."""
    await callback.answer()
    if not callback.message:
        return

    data = await state.get_data()
    cart = data.get("cart", [])
    if not cart:
        await callback.message.answer("El carrito está vacío.")
        await state.clear()
        return

    total = sum(it["subtotal"] for it in cart)
    await state.set_state(SaleCartState.waiting_payment_method)

    await callback.message.answer(
        f"💳 **Medio de Pago**\n\n"
        f"Total a cobrar: **{format_cop(total)}**\n\n"
        "¿Cómo le pagaron?",
        reply_markup=get_payment_methods_keyboard(),
        parse_mode="Markdown",
    )


async def show_sale_review_screen(target: Message, state: FSMContext) -> None:
    """Despliega la pantalla de confirmación previa para contado o fiado."""
    data = await state.get_data()
    cart = data.get("cart", [])
    total = sum(it["subtotal"] for it in cart)
    payment_method = data.get("payment_method", "efectivo")
    customer_name = data.get("customer_name")

    action_token = uuid.uuid4().hex[:12]
    await state.update_data(action_token=action_token)
    await state.set_state(SaleCartState.waiting_confirmation)

    if payment_method == "fiado":
        pm_label = "📒 Fiado (a crédito)"
    elif payment_method == "transferencia":
        pm_label = "📱 Transferencia"
    else:
        pm_label = "💵 Efectivo"

    lines = [
        "🧾 **Revisión de Venta**\n━━━━━━━━━━━━━━━━━━━━"
    ]
    for idx, it in enumerate(cart, 1):
        lines.append(
            f"{idx}. {it['name']} ({it['presentation']})\n"
            f"   {it['quantity']} unid. x {format_cop(it['unit_price'])} = `{format_cop(it['subtotal'])}`"
        )
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"• **Total venta:** `{format_cop(total)}`")
    lines.append(f"• **Medio de pago:** {pm_label}")

    if payment_method == "fiado" and customer_name:
        lines.append(f"• **Cliente:** 👤 {customer_name}")
        lines.append(f"• **Se creará una deuda por:** `{format_cop(total)}`")

    lines.append("\n¿Desea confirmar y registrar esta operación?")

    await target.answer(
        "\n".join(lines),
        reply_markup=get_sale_review_keyboard(action_token),
        parse_mode="Markdown",
    )


@sales_router.callback_query(SaleCartState.waiting_payment_method, F.data.startswith("pay:"))
async def handle_payment_method_chosen(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Selección de medio de pago: si es fiado, pide cliente; si no, va a revisión."""
    await callback.answer()
    if not callback.message or not current_store:
        return

    payment_method = callback.data.split(":")[1]

    if payment_method == "fiado":
        await state.update_data(payment_method="fiado")
        await state.set_state(SaleCartState.waiting_customer_selection)
        customers = await search_customers(session, current_store.id, active_only=True, limit=20)
        if not customers:
            await callback.message.answer(
                "📒 **Venta a Crédito (Fiado)**\n\n"
                "Aún no tiene clientes registrados para fiarles.\n"
                "Por favor escriba el **nombre del cliente** para crearlo de inmediato:",
                parse_mode="Markdown",
            )
            await state.set_state(SaleCartState.waiting_new_customer_name)
            return

        await callback.message.answer(
            "📒 **Venta a Crédito (Fiado)**\n\n"
            "Seleccione el cliente a quien le registrará este fiado, o cree uno nuevo:",
            reply_markup=get_sale_customer_picker_keyboard(customers, page=0),
            parse_mode="Markdown",
        )
        return

    await state.update_data(payment_method=payment_method, customer_id=None, customer_name=None)
    await show_sale_review_screen(callback.message, state)


@sales_router.callback_query(SaleCartState.waiting_customer_selection, F.data.startswith("pay:c_sel:"))
async def handle_sale_customer_selected(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Cliente seleccionado para la venta fiada."""
    await callback.answer()
    if not callback.message or not current_store:
        return

    cust_id = int(callback.data.split(":")[2])
    customer = await get_customer_by_id_srv(session, current_store.id, cust_id)
    if not customer:
        await callback.message.answer("Cliente no encontrado.")
        return

    await state.update_data(customer_id=customer.id, customer_name=customer.display_name)
    await show_sale_review_screen(callback.message, state)


@sales_router.callback_query(SaleCartState.waiting_customer_selection, F.data.startswith("pay:c_pg:"))
async def handle_sale_customer_pagination(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Paginación de clientes en la selección de fiado."""
    await callback.answer()
    if not callback.message or not current_store:
        return

    page = int(callback.data.split(":")[2])
    customers = await search_customers(session, current_store.id, active_only=True, limit=50)
    await callback.message.edit_reply_markup(
        reply_markup=get_sale_customer_picker_keyboard(customers, page=page)
    )


@sales_router.callback_query(SaleCartState.waiting_customer_selection, F.data == "pay:c_new")
async def handle_sale_customer_new_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    """Pide el nombre del nuevo cliente al vuelo."""
    await callback.answer()
    if not callback.message:
        return
    await state.set_state(SaleCartState.waiting_new_customer_name)
    await callback.message.answer(
        "➕ **Nuevo cliente para fiado**\n\n"
        "Escriba el nombre del nuevo cliente (ejemplo: *Don Jaime Pérez*):",
        parse_mode="Markdown",
    )


@sales_router.message(SaleCartState.waiting_new_customer_name, F.text, ~F.text.startswith("/"))
async def handle_sale_new_customer_name_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Crea el cliente al vuelo y avanza a la pantalla de revisión."""
    if not current_store or not message.text:
        return
    raw_name = message.text.strip()
    if len(raw_name) < 2:
        await message.answer("El nombre debe tener al menos 2 letras. Escríbalo de nuevo:")
        return

    try:
        new_cust = await create_customer(session, current_store.id, name=raw_name)
    except DuplicateCustomerError:
        customers = await search_customers(session, current_store.id, query_text=raw_name, active_only=True)
        if customers:
            new_cust = customers[0]
        else:
            await message.answer("Ya tiene un cliente con ese nombre. Escriba otro nombre o agregue apellido:")
            return

    await state.update_data(customer_id=new_cust.id, customer_name=new_cust.display_name)
    await show_sale_review_screen(message, state)


@sales_router.callback_query(SaleCartState.waiting_confirmation, F.data.startswith("s:ok:"))
async def handle_sale_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """
    Ejecuta la venta transaccional:
    - Revalida stock con SELECT FOR UPDATE.
    - Descuenta existencias, guarda venta y movimientos.
    - Si es fiado, genera Receivable y no toca caja.
    - Idempotencia garantizada por token.
    """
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

    cart = data.get("cart", [])
    payment_method = data.get("payment_method", "efectivo")
    customer_id = data.get("customer_id")
    customer_name = data.get("customer_name")
    idemp_key = f"sale:{current_store.id}:{token}"

    sale_items_payload = [
        {"product_id": it["product_id"], "quantity": it["quantity"]}
        for it in cart
    ]

    try:
        sale = await create_sale(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            items=sale_items_payload,
            payment_method=payment_method,
            customer_id=customer_id,
            idempotency_key=idemp_key,
        )
    except InsufficientStockSaleError as isse:
        # Si otra venta simultánea consumió el stock en el último segundo
        await callback.message.answer(
            f"⚠️ **No se pudo completar la venta:**\n\n"
            f"{isse.product_name} ya no tiene existencias suficientes (disponibles: {isse.current_stock}).\n\n"
            "Su carrito sigue guardado para que pueda ajustarlo:",
            parse_mode="Markdown",
        )
        await show_cart_screen(callback.message, state)
        return
    except IdempotencyViolationError:
        await callback.message.answer(
            "Esta venta ya fue confirmada previamente.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al registrar venta: %s", exc, exc_info=True)
        await callback.message.answer(
            "Ocurrió un error al procesar la venta. Por favor intente de nuevo sin perder su carrito.",
        )
        await show_cart_screen(callback.message, state)
        return

    # Limpiar estado FSM al haber completado con éxito
    await state.clear()

    if sale.payment_method == "fiado":
        c_label = customer_name or (sale.receivable.customer.name if sale.receivable and sale.receivable.customer else "Cliente")
        success_text = (
            f"✅ **¡Venta fiada {sale.invoice_code} registrada con éxito!** 📒\n\n"
            f"• Cliente: **{c_label}**\n"
            f"• Total fiado: `{format_cop(sale.total)}`\n"
            f"• Hora: {sale.formatted_time}\n\n"
            "El inventario fue descontado y la deuda quedó registrada en Fiados.\n"
            "*(No ingresa dinero en caja hasta registrar los abonos).*"
        )
    else:
        pm_name = "Efectivo" if sale.payment_method == "efectivo" else "Transferencia"
        success_text = (
            f"✅ **¡Venta {sale.invoice_code} registrada con éxito!** 🎉\n\n"
            f"• Total cobrado: `{format_cop(sale.total)}`\n"
            f"• Medio de pago: {pm_name}\n"
            f"• Hora: {sale.formatted_time}\n\n"
            "El inventario y el dinero en caja ya fueron actualizados."
        )

    buttons = [
        [
            InlineKeyboardButton(text="🧾 Ver detalle", callback_data=f"s:v:{sale.id}"),
            InlineKeyboardButton(text="🛒 Nueva venta", callback_data="menu:sale"),
        ],
        [
            InlineKeyboardButton(text="🏠 Menú principal", callback_data="menu:back"),
        ]
    ]

    await callback.message.answer(
        success_text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


# =====================================================================
# 5. Historial de Ventas de Hoy y Detalle
# =====================================================================

@sales_router.callback_query(F.data.startswith("s:hist:"))
@sales_router.message(Command("ventas"))
async def handle_sales_history(
    event: Message | CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra el historial y resumen de ventas de hoy."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
        page = int(event.data.split(":")[2]) if len(event.data.split(":")) > 2 else 0
    else:
        message = event
        page = 0

    if not current_store or not message:
        return

    summary = await get_today_sales_summary(session, current_store.id)
    sales = summary["sales"]

    if not sales:
        await message.answer(
            "Aún no ha registrado ventas hoy. Presione **🛒 Registrar venta** en el menú para comenzar.",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    cancelled_count = summary["cancelled_count"]
    cancelled_str = f" ({cancelled_count} anuladas)" if cancelled_count > 0 else ""
    fiado_str = f"\n• **Fiado:** `{format_cop(summary.get('total_fiado', 0))}`" if summary.get("total_fiado", 0) > 0 else ""

    header = (
        f"📊 **Ventas de Hoy - {current_store.name}**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Total ventas confirmadas:** `{format_cop(summary['total_amount'])}`\n"
        f"• **Transacciones:** {summary['confirmed_count']} confirmadas{cancelled_str}\n"
        f"• **Efectivo:** `{format_cop(summary['total_efectivo'])}`\n"
        f"• **Transferencia:** `{format_cop(summary['total_transferencia'])}`"
        f"{fiado_str}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        "Seleccione una venta para ver su detalle:"
    )

    await message.answer(
        header,
        reply_markup=get_sales_history_keyboard(sales, page=page),
        parse_mode="Markdown",
    )


@sales_router.callback_query(F.data.startswith("s:v:"))
async def handle_view_sale_detail(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra el detalle completo de una venta."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    sale_id = int(callback.data.split(":")[2])
    sale = await get_sale_by_id(session, current_store.id, sale_id)
    if not sale:
        await callback.message.answer("Venta no encontrada.")
        return

    status_icon = "🟢 Confirmada" if sale.status == "confirmada" else "🔴 ANULADA"
    if sale.payment_method == "fiado":
        pm_name = "📒 Fiado (a crédito)"
    elif sale.payment_method == "transferencia":
        pm_name = "📱 Transferencia"
    else:
        pm_name = "💵 Efectivo"

    lines = [
        f"🧾 **Detalle de Venta {sale.invoice_code}**",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• **Fecha y hora:** {sale.formatted_datetime}",
        f"• **Estado:** {status_icon}",
        f"• **Medio de pago:** {pm_name}",
    ]

    if sale.payment_method == "fiado" and sale.receivable:
        cust_name = sale.receivable.customer.display_name if sale.receivable.customer else "Cliente"
        rec_status = "Pagada ✅" if sale.receivable.status == "pagada" else ("Pendiente ⏳" if sale.receivable.status == "pendiente" else "Anulada 🚫")
        lines.append(f"• **Cliente:** 👤 {cust_name}")
        lines.append(f"• **Estado fiado:** {rec_status}")
        lines.append(f"• **Saldo por cobrar:** `{format_cop(sale.receivable.pending_balance)}`")

    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append("**Productos vendidos:**")

    for it in sale.items:
        prod_name = f"{it.product.name} ({it.product.presentation})" if it.product else "Producto"
        lines.append(
            f"• {prod_name}\n"
            f"  {it.quantity} x {format_cop(it.unit_price)} = `{format_cop(it.subtotal)}`"
        )

    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"• **Total cobrado:** `{format_cop(sale.total)}`")

    if sale.status == "anulada":
        lines.append(f"\n⚠️ **Motivo anulación:** {sale.cancelled_reason}")

    await callback.message.answer(
        "\n".join(lines),
        reply_markup=get_sale_detail_keyboard(sale),
        parse_mode="Markdown",
    )


# =====================================================================
# 6. Anulación de Ventas
# =====================================================================

@sales_router.callback_query(F.data.startswith("s:anul:"))
async def handle_cancel_sale_prompt(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Solicita el motivo obligatorio para anular la venta."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    sale_id = int(callback.data.split(":")[2])
    sale = await get_sale_by_id(session, current_store.id, sale_id)
    if not sale or sale.status != "confirmada":
        await callback.message.answer("Esta venta no puede ser anulada.")
        return

    await state.clear()
    await state.update_data(cancel_sale_id=sale.id)
    await state.set_state(SaleCancelState.waiting_reason)

    await callback.message.answer(
        f"⚠️ **Anulación de Venta {sale.invoice_code}**\n\n"
        "Esta operación repone el inventario y revierte el dinero cobrado.\n\n"
        "Por favor escriba el **motivo obligatorio** de la anulación\n"
        "(ejemplo: *Cliente devolvió el producto*, *Error al digitar precio*):",
        parse_mode="Markdown",
    )


@sales_router.message(SaleCancelState.waiting_reason, F.text, ~F.text.startswith("/"))
async def handle_cancel_sale_reason_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Pide confirmación antes de revertir."""
    reason = message.text.strip()
    if len(reason) < 3:
        await message.answer("El motivo debe tener al menos 3 letras. Escríbalo de nuevo:")
        return

    data = await state.get_data()
    sale_id = data["cancel_sale_id"]

    sale = await get_sale_by_id(session, current_store.id, sale_id)
    if not sale:
        await message.answer("Venta no encontrada.")
        await state.clear()
        return

    await state.update_data(cancel_reason=reason)
    await state.set_state(SaleCancelState.waiting_confirmation)

    review = (
        f"⚠️ **Confirmar Anulación de Venta {sale.invoice_code}**\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• Total a devolver: `{format_cop(sale.total)}`\n"
        f"• Motivo: {reason}\n\n"
        "¿Desea anular esta venta de forma definitiva?"
    )

    await message.answer(
        review,
        reply_markup=get_cancel_sale_confirm_keyboard(sale.id),
        parse_mode="Markdown",
    )


@sales_router.callback_query(SaleCancelState.waiting_confirmation, F.data.startswith("s:anul_c:"))
async def handle_cancel_sale_execute(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Ejecuta la anulación transaccional."""
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    data = await state.get_data()
    sale_id = int(callback.data.split(":")[2])
    reason = data.get("cancel_reason", "Anulación solicitada")
    token = uuid.uuid4().hex[:10]
    idemp_key = f"cancel:{current_store.id}:{sale_id}:{token}"

    try:
        cancelled = await cancel_sale(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            sale_id=sale_id,
            reason=reason,
            idempotency_key=idemp_key,
        )
    except SaleAlreadyCancelledError:
        await callback.message.answer("Esta venta ya había sido anulada previamente.")
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al anular venta: %s", exc)
        await callback.message.answer("Ocurrió un error al anular la venta.")
        await state.clear()
        return

    await state.clear()
    await callback.message.answer(
        f"🚫 **Venta {cancelled.invoice_code} anulada con éxito.**\n\n"
        f"• El inventario de los productos fue repuesto.\n"
        f"• Se registró la salida de `{format_cop(cancelled.total)}` de la caja.",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown",
    )
