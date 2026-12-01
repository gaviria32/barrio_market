"""Controlador de lenguaje natural para el asistente de BarrioMarket.

Este módulo recibe los mensajes de texto enviados por el usuario,
los analiza con Groq LLM mediante ``parse_intent`` y ejecuta o redirige a
la funcionalidad correspondiente del sistema:
- Saludo matutino automático y alerta de stock bajo
- Configurar umbral de stock bajo
- Generación, edición y confirmación/cancelación de órdenes de reabastecimiento
- Aumentar stock de productos recibidos (add_stock) con desambiguación si hay varias opciones
- Ver menú principal (show_menu)
- Iniciar flujo de venta interactivo / fiado (start_sale_flow)
- Registrar venta directa (register_sale) resolviendo ambigüedades con botones si hay múltiples coincidencias
- Crear clientes directo o guiado (create_customer)
- Consultar clientes (list_customers)
- Crear productos directo o guiado (add_product)
- Consultar inventario (list_products)
- Consultar fiados / deudas (get_debts)
- Registrar abonos (register_payment)
- Registrar gastos directo o guiado (register_expense)
- Balance de caja y reportes (get_balance)
- Ayuda y orientación
"""

from datetime import datetime
import logging
import pytz
from aiogram import F, Router, types
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.credit import get_customer_menu_keyboard
from app.bot.keyboards.expenses import get_expense_categories_keyboard
from app.bot.keyboards.inventory import get_categories_keyboard
from app.bot.keyboards.menu import get_main_menu_keyboard
from app.bot.states.credit import CustomerCreateState
from app.bot.states.expenses import ExpenseCreateState
from app.bot.states.inventory import ProductCreateState
from app.bot.states.restock import RestockOrderState
from app.bot.keyboards.sales import get_stock_insufficient_keyboard
from app.bot.states.sales import BatchSaleVisionState, SaleCartState
from app.services import vision_service
from app.bot.handlers.sales import (
    add_item_to_cart_and_show,
    prompt_quantity_for_product,
    show_cart_screen,
    show_sale_review_screen,
)
from app.models.product import Product
from app.models.store import Store
from app.models.user import User
from app.services import (
    credit_service,
    customer_service,
    expense_service,
    product_service,
    report_service,
    restock_service,
    sales_service,
)
from app.utils.currency import format_cop
from app.utils.nlp_parser import parse_intent

logger = logging.getLogger(__name__)

nlp_router = Router(name="nlp")

BOGOTA_TZ = pytz.timezone("America/Bogota")


# =====================================================================
# Helper para obtener productos con stock bajo según el umbral de la tienda
# =====================================================================

async def get_low_stock_products_by_threshold(session: AsyncSession, store_id: int, threshold: int) -> list[Product]:
    """Obtiene los productos activos cuyo current_stock es menor estricto al umbral."""
    stmt = (
        select(Product)
        .where(
            Product.store_id == store_id,
            Product.is_active == True,
            Product.current_stock < threshold,
        )
        .order_by(Product.current_stock.asc(), Product.name.asc())
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())


def render_restock_order_message(order: restock_service.RestockOrder) -> tuple[str, InlineKeyboardMarkup]:
    """Genera el texto formateado y el teclado interactivo para revisar/modificar la orden."""
    lines = [
        "📦 **Orden de Reabastecimiento a Proveedores**\n━━━━━━━━━━━━━━━━━━━━"
    ]
    total_cost = 0

    if not order.items:
        lines.append("*(La orden está vacía. No hay productos pendientes por pedir)*")
    else:
        for idx, it in enumerate(order.items, 1):
            subtotal = it.order_quantity * it.unit_cost
            total_cost += subtotal
            cost_str = f" · Est. {format_cop(subtotal)}" if subtotal > 0 else ""
            lines.append(
                f"{idx}. **{it.name}** ({it.presentation})\n"
                f"   • Stock actual: `{it.current_stock}` uds | Pedir: `{it.order_quantity}` uds{cost_str}"
            )

    lines.append("━━━━━━━━━━━━━━━━━━━━")
    if total_cost > 0:
        lines.append(f"**Costo estimado total:** `{format_cop(total_cost)}`")

    lines.append("\n¿Desea modificar las cantidades, confirmar el envío o cancelarla?")

    buttons = []
    if order.items:
        for it in order.items:
            buttons.append([
                InlineKeyboardButton(
                    text=f"✏️ Cambiar cant. {it.name[:18]}",
                    callback_data=f"restock:edit:{it.product_id}"
                )
            ])

    action_buttons = []
    if order.items:
        action_buttons.append(
            InlineKeyboardButton(text="✅ Confirmar orden", callback_data="restock:confirm")
        )
    action_buttons.append(
        InlineKeyboardButton(text="❌ Cancelar orden", callback_data="restock:cancel")
    )
    buttons.append(action_buttons)

    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


# =====================================================================
# Callbacks para la gestión de la orden de reabastecimiento
# =====================================================================

@nlp_router.callback_query(F.data == "restock:generate")
async def handle_generate_restock_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Genera la orden de compra a partir de los productos con bajo stock."""
    await callback.answer()
    if not callback.message or not current_store:
        return

    threshold = restock_service.get_low_stock_threshold(current_store.id)
    low_prods = await get_low_stock_products_by_threshold(session, current_store.id, threshold)

    if not low_prods:
        await callback.message.answer(
            f"🎉 ¡Excelente! No tienes productos por debajo de `{threshold}` unidades actualmente."
        )
        return

    items = []
    for p in low_prods:
        suggested_qty = max(10, (threshold - p.current_stock) + 5)
        items.append(
            restock_service.RestockItem(
                product_id=p.id,
                name=p.name,
                presentation=p.presentation,
                current_stock=p.current_stock,
                order_quantity=suggested_qty,
                unit_cost=p.cost or 0,
            )
        )

    order = restock_service.create_or_update_restock_order(current_store.id, items)
    text, keyboard = render_restock_order_message(order)
    await callback.message.answer(text, reply_markup=keyboard, parse_mode="Markdown")


@nlp_router.callback_query(F.data.startswith("restock:edit:"))
async def handle_restock_edit_item(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Solicita la nueva cantidad para un ítem de la orden de reabastecimiento."""
    await callback.answer()
    if not callback.message or not current_store:
        return

    product_id = int(callback.data.split(":")[2])
    order = restock_service.get_active_restock_order(current_store.id)
    if not order:
        await callback.message.answer("No hay ninguna orden de reabastecimiento activa.")
        return

    target_item = next((it for it in order.items if it.product_id == product_id), None)
    if not target_item:
        await callback.message.answer("El producto no se encuentra en la orden.")
        return

    await state.update_data(restock_editing_pid=product_id, restock_editing_name=target_item.name)
    await state.set_state(RestockOrderState.waiting_edit_item_qty)

    await callback.message.answer(
        f"✏️ Ingrese la **nueva cantidad de unidades a pedir** para **{target_item.name}**\n"
        f"*(Cantidad actual en la orden: {target_item.order_quantity}. Ingrese 0 para quitarlo de la orden)*:",
        parse_mode="Markdown"
    )


@nlp_router.message(RestockOrderState.waiting_edit_item_qty, F.text, ~F.text.startswith("/"))
async def handle_restock_new_qty_input(
    message: types.Message,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Aplica la nueva cantidad del producto en la orden y vuelve a mostrar el resumen."""
    if not current_store or not message.text:
        return

    raw = message.text.strip().replace(" ", "")
    if not raw.isdigit():
        await message.answer("Por favor ingrese un número entero mayor o igual a 0:")
        return

    new_qty = int(raw)
    data = await state.get_data()
    product_id = data.get("restock_editing_pid")

    order = restock_service.update_restock_item_qty(current_store.id, product_id, new_qty)
    await state.clear()

    if not order:
        await message.answer("La orden ya no está activa.")
        return

    text, keyboard = render_restock_order_message(order)
    await message.answer(f"✅ Cantidad actualizada.\n\n{text}", reply_markup=keyboard, parse_mode="Markdown")


@nlp_router.callback_query(F.data == "restock:confirm")
async def handle_restock_confirm(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Simula el envío de la orden de compra al proveedor y finaliza."""
    await callback.answer("Orden enviada")
    if not callback.message or not current_store:
        return

    order = restock_service.get_active_restock_order(current_store.id)
    if not order or not order.items:
        await callback.message.answer("No hay productos en la orden de reabastecimiento.")
        return

    order_summary_items = [f"• {it.name} ({it.presentation}): {it.order_quantity} uds" for it in order.items]
    items_count = len(order.items)
    total_units = sum(it.order_quantity for it in order.items)

    restock_service.clear_restock_order(current_store.id)
    await state.clear()

    await callback.message.answer(
        f"🚚 **¡Orden de Reabastecimiento Enviada con Éxito al Proveedor!** 🎉\n━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Tienda:** {current_store.name}\n"
        f"• **Productos pedidos ({items_count}):**\n" + "\n".join(order_summary_items) + "\n"
        f"• **Total de unidades solicitadas:** `{total_units}`\n"
        f"• **Estado:** En proceso de despacho por proveedor\n━━━━━━━━━━━━━━━━━━━━\n"
        "Te notificaremos cuando los productos hayan llegado a la tienda.",
        parse_mode="Markdown"
    )


@nlp_router.callback_query(F.data == "restock:cancel")
async def handle_restock_cancel(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Cancela y descarta la orden de reabastecimiento."""
    await callback.answer("Orden cancelada")
    if not current_store or not callback.message:
        return

    restock_service.clear_restock_order(current_store.id)
    await state.clear()
    await callback.message.answer("❌ La orden de reabastecimiento ha sido cancelada y descartada.")


# =====================================================================
# Callbacks para resolución de ambigüedad y creación desde NLP
# =====================================================================

@nlp_router.callback_query(F.data.startswith("nlp_sel_stock:"))
async def handle_nlp_add_stock_selected(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Procesa el ingreso de stock tras resolver ambigüedad con botones."""
    await callback.answer()
    if not callback.message or not current_store or not current_user:
        return

    product_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    quantity = int(data.get("nlp_stock_quantity", 1))
    reason = data.get("nlp_stock_reason", "Reabastecimiento")

    product = await product_service.get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("El producto seleccionado ya no está disponible.")
        await state.clear()
        return

    try:
        updated_prod, _ = await product_service.register_inventory_movement(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            product_id=product.id,
            movement_type="entrada",
            quantity=quantity,
            reason=reason,
        )
        await state.clear()

        await callback.message.answer(
            f"📥 **¡Inventario actualizado con éxito!** 📦\n\n"
            f"• Producto: **{updated_prod.name}** ({updated_prod.presentation})\n"
            f"• Unidades ingresadas: `+{quantity}`\n"
            f"• Stock total actual: `{updated_prod.current_stock}` unidades\n"
            f"• Motivo: {reason}",
            parse_mode="Markdown"
        )
    except Exception as exc:
        logger.error("Error al registrar entrada de stock tras selección: %s", exc, exc_info=True)
        await callback.message.answer(f"⚠️ Error al ingresar el stock: {exc}")
        await state.clear()



async def proceed_nlp_sale_flow(
    target: types.Message,
    session: AsyncSession,
    current_store: Store,
    state: FSMContext,
    product: Product,
    quantity: int,
    payment_method: str | None,
    customer_name: str | None,
) -> None:
    """Agrega el producto al carrito y avanza el flujo de venta inteligentemente:
    - Si el usuario ya especificó medio de pago (y cliente si es fiado), no le vuelve a preguntar
      y lo lleva directo a la pantalla de revisión final (show_sale_review_screen) con idempotencia.
    - Si no especificó medio de pago o faltan datos, muestra la pantalla del carrito (show_cart_screen)
      para que continúe el flujo estándar.
    """
    data = await state.get_data()
    cart = data.get("cart", [])

    unit_price = product.price
    name = product.name
    pres = product.presentation

    found = False
    for item in cart:
        if item["product_id"] == product.id:
            item["quantity"] += quantity
            item["subtotal"] = item["quantity"] * unit_price
            found = True
            break

    if not found:
        cart.append({
            "product_id": product.id,
            "name": name,
            "presentation": pres,
            "unit_price": unit_price,
            "quantity": quantity,
            "subtotal": quantity * unit_price,
        })

    await state.update_data(cart=cart)

    # Si se especificó fiado con nombre de cliente
    if payment_method == "fiado":
        if customer_name:
            customers = await customer_service.search_customers(
                session, current_store.id, query_text=customer_name, active_only=True
            )
            if customers:
                customer = customers[0]
            else:
                customer = await customer_service.create_customer(session, current_store.id, name=customer_name)

            await state.update_data(
                payment_method="fiado",
                customer_id=customer.id,
                customer_name=customer.display_name,
            )
            await show_sale_review_screen(target, state)
            return
        else:
            # Fiado pero sin nombre de cliente: ir a selección de cliente
            await state.update_data(payment_method="fiado")
            await state.set_state(SaleCartState.waiting_customer_selection)
            customers = await customer_service.search_customers(session, current_store.id, active_only=True, limit=20)
            if not customers:
                await target.answer(
                    "📒 **Venta a Crédito (Fiado)**\n\n"
                    "Aún no tiene clientes registrados para fiarles.\n"
                    "Por favor escriba el **nombre del cliente** para crearlo de inmediato:",
                    parse_mode="Markdown",
                )
                await state.set_state(SaleCartState.waiting_new_customer_name)
                return

            from app.bot.keyboards.sales import get_sale_customer_picker_keyboard
            await target.answer(
                "📒 **Venta a Crédito (Fiado)**\n\n"
                "Seleccione el cliente a quien le registrará este fiado, o cree uno nuevo:",
                reply_markup=get_sale_customer_picker_keyboard(customers, page=0),
                parse_mode="Markdown",
            )
            return

    # Si se especificó transferencia explícita
    if payment_method == "transferencia":
        await state.update_data(payment_method="transferencia", customer_id=None, customer_name=None)
        await show_sale_review_screen(target, state)
        return

    # Si no hubo pago explícito previo (o es efectivo por defecto sin forzar revisión automática),
    # muestra el carrito estándar para que el tendero pueda agregar más productos o cobrar
    await show_cart_screen(target, state)


@nlp_router.callback_query(F.data.startswith("nlp_sel_prod:"))
async def handle_nlp_product_selected(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Procesa la selección de producto cuando hubo ambigüedad en venta (múltiples opciones).
    Integra el flujo estándar: si no se dio cantidad, pide la cantidad con prompt_quantity_for_product.
    Si se dio cantidad, valida el stock y agrega al carrito con add_item_to_cart_and_show.
    """
    await callback.answer()
    if not callback.message or not current_store or not current_user:
        return

    product_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    quantity = data.get("nlp_quantity")

    product = await product_service.get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("El producto seleccionado ya no está disponible.")
        await state.clear()
        return

    if product.current_stock <= 0:
        await callback.message.answer(
            f"❌ El producto **{product.name} ({product.presentation})** está **agotado** (0 unidades disponibles).\n\n"
            "Escriba otro producto para continuar:",
            parse_mode="Markdown",
        )
        await state.set_state(SaleCartState.waiting_product_search)
        return

    # Si el usuario NO especificó cantidad en su mensaje, seguir el flujo estándar pidiendo cantidad
    if not quantity:
        await prompt_quantity_for_product(callback.message, state, product)
        return

    qty = int(quantity)
    # Si especificó cantidad pero supera el stock disponible
    if qty > product.current_stock:
        await state.update_data(
            selected_product_id=product.id,
            selected_product_name=product.name,
            selected_product_pres=product.presentation,
            selected_product_price=product.price,
            selected_product_stock=product.current_stock,
            pending_requested_qty=qty,
        )
        await state.set_state(SaleCartState.handling_stock_insufficient)
        await callback.message.answer(
            f"⚠️ **Stock insuficiente**\n\n"
            f"Usted pidió **{qty}** unidades de **{product.name} ({product.presentation})**, pero solo tiene **{product.current_stock}** disponibles en inventario.\n\n"
            "¿Qué desea hacer?",
            reply_markup=get_stock_insufficient_keyboard(product.id, product.current_stock),
            parse_mode="Markdown",
        )
        return

    # Cantidad válida: preparar datos en FSM y avanzar inteligentemente
    await state.update_data(
        selected_product_id=product.id,
        selected_product_name=product.name,
        selected_product_pres=product.presentation,
        selected_product_price=product.price,
        selected_product_stock=product.current_stock,
    )
    payment_method = data.get("nlp_payment_method")
    customer_name = data.get("nlp_customer_name")
    await proceed_nlp_sale_flow(
        target=callback.message,
        session=session,
        current_store=current_store,
        state=state,
        product=product,
        quantity=qty,
        payment_method=payment_method,
        customer_name=customer_name,
    )


@nlp_router.callback_query(F.data.startswith("nlp_add_prod:"))
async def handle_nlp_add_product_prompt(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Inicia el flujo de creación de producto con el nombre prellenado desde el intento de venta o ingreso."""
    await callback.answer()
    if not callback.message:
        return

    prod_name = callback.data.split(":", 1)[1]
    await state.clear()
    await state.update_data(name=prod_name)
    await state.set_state(ProductCreateState.waiting_category)

    await callback.message.answer(
        f"➕ **Creando producto: {prod_name}**\n\n"
        "Seleccione la categoría del producto o escriba una personalizada:",
        reply_markup=get_categories_keyboard(),
        parse_mode="Markdown",
    )


@nlp_router.callback_query(F.data == "nlp_cancel_add")
async def handle_nlp_cancel_add(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Cancela la creación del producto o la selección."""
    await callback.answer("Operación descartada")
    await state.clear()
    if callback.message:
        await callback.message.answer("Entendido. Operación cancelada.")



# =====================================================================
# Reconocimiento de registros de ventas manuscritos mediante Visión
# =====================================================================

_PACKAGING_STOPWORDS = {
    "bolsa", "bolsas", "paquete", "paquetes", "tarro", "tarros",
    "botella", "botellas", "caja", "cajas", "lata", "latas",
    "frasco", "frascos", "sobre", "sobres", "libra", "libras",
    "kilo", "kilos", "litro", "litros", "unidad", "unidades",
    "de", "del", "la", "el", "un", "una", "en",
}


def _parse_monetary_value(val: object) -> int | None:
    """Convierte un valor monetario (int, float o str como '$8.000') a entero."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(val) if val > 0 else None
    cleaned = re.sub(r"[^\d]", "", str(val))
    return int(cleaned) if cleaned and int(cleaned) > 0 else None


async def _match_product_from_vision(
    session: AsyncSession,
    store_id: int,
    raw_name: str,
) -> Product | None:
    """Busca un producto en inventario tolerando palabras de empaque o presentación."""
    if not raw_name:
        return None

    matches = await product_service.search_products(session, store_id, query_text=raw_name)
    if not matches:
        tokens = [t for t in raw_name.lower().split() if t not in _PACKAGING_STOPWORDS]
        if tokens:
            cleaned_query = " ".join(tokens)
            matches = await product_service.search_products(session, store_id, query_text=cleaned_query)

    if not matches:
        return None

    exact = [p for p in matches if p.name.strip().lower() == raw_name.lower()]
    return exact[0] if exact else matches[0]


@nlp_router.message(F.photo, StateFilter(None))
async def handle_sales_sheet_photo(
    message: types.Message,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Interpreta una fotografía de una libreta o registro de ventas enviado por el tendero."""
    if not current_user or not current_store or not message.photo:
        return

    wait_msg = await message.answer(
        "🔎 **Analizando fotografía de la libreta...**\n\n"
        "Estoy interpretando los renglones, productos, cantidades y clientes anotados. Un momento por favor.",
        parse_mode="Markdown",
    )

    try:
        # Descargar la foto con mayor resolución enviada por el usuario
        photo = message.photo[-1]
        bot = message.bot
        file_info = await bot.get_file(photo.file_id)
        file_stream = await bot.download_file(file_info.file_path)
        image_bytes = file_stream.read()

        # Extraer ventas con modelo de visión multimodal
        extracted = vision_service.extract_sales_from_image(image_bytes)
        sales_raw = extracted.get("sales", [])

        if not sales_raw:
            notes = extracted.get("notes", "No pude identificar renglones claros de ventas en la imagen.")
            await wait_msg.edit_text(
                f"⚠️ {notes}\n\n"
                "Asegúrate de que la foto tenga buena iluminación y que los registros de la libreta sean legibles.",
                parse_mode="Markdown",
            )
            return

        # Cotejar cada venta extraída con el inventario de la tienda
        processed_sales = []
        unmatched_items = []
        missing_qty_items = []

        for item in sales_raw:
            raw_name = (item.get("product_name") or "").strip()
            raw_qty = item.get("quantity")
            qty = int(raw_qty) if raw_qty is not None and int(raw_qty) > 0 else None
            pm = (item.get("payment_method") or "efectivo").lower()
            if pm not in ("efectivo", "transferencia", "fiado"):
                pm = "efectivo"
            cust_name = (item.get("customer_name") or "").strip() or None

            matched_product = await _match_product_from_vision(session, current_store.id, raw_name)

            if matched_product:
                if qty is None:
                    parsed_total = _parse_monetary_value(item.get("total")) or _parse_monetary_value(item.get("unit_price"))
                    if parsed_total and matched_product.price > 0 and parsed_total >= matched_product.price:
                        inferred_qty = round(parsed_total / matched_product.price)
                        if inferred_qty >= 1:
                            qty = inferred_qty

                sale_data = {
                    "product_id": matched_product.id,
                    "product_name": matched_product.name,
                    "presentation": matched_product.presentation,
                    "quantity": qty,
                    "unit_price": matched_product.price,
                    "subtotal": (matched_product.price * qty) if qty else None,
                    "payment_method": pm,
                    "customer_name": cust_name,
                    "has_stock": (matched_product.current_stock >= (qty or 1)),
                    "current_stock": matched_product.current_stock,
                }
                processed_sales.append(sale_data)
                if qty is None:
                    missing_qty_items.append(sale_data)
            else:
                qty_display = f"x{qty}" if qty else "sin cantidad"
                unmatched_items.append(f"{raw_name} ({qty_display})")

        if not processed_sales:
            await wait_msg.edit_text(
                f"⚠️ Detecté los productos: *{', '.join(unmatched_items)}*, "
                "pero ninguno coincide con el inventario registrado en tu tienda.\n\n"
                "Por favor añade primero estos productos a tu inventario.",
                parse_mode="Markdown",
            )
            return

        # Si hay productos a los que les falta la cantidad especificada en la foto
        if missing_qty_items:
            # Guardamos el lote completo y el índice del primer producto con cantidad faltante
            first_missing_idx = next(i for i, s in enumerate(processed_sales) if s["quantity"] is None)
            target_item = processed_sales[first_missing_idx]
            await state.set_state(BatchSaleVisionState.waiting_missing_quantities)
            await state.update_data(
                batch_sales=processed_sales,
                unmatched_items=unmatched_items,
                current_missing_index=first_missing_idx,
            )

            await wait_msg.edit_text(
                f"📝 **Cantidad requerida**\n\n"
                f"En la foto detecté: **{target_item['product_name']} ({target_item['presentation']})**"
                + (f" para **{target_item['customer_name']}** (Fiado)" if target_item['payment_method'] == 'fiado' else "")
                + f", pero **no tiene cantidad anotada**.\n\n"
                f"¿Cuántas unidades se vendieron? *(Stock disponible: {target_item['current_stock']})*\n"
                "Escribe el número entero:",
                parse_mode="Markdown",
            )
            return

        # Si todos tienen cantidad, mostrar el resumen de confirmación
        total_batch = sum(s["subtotal"] for s in processed_sales if s["subtotal"])
        await state.set_state(BatchSaleVisionState.waiting_confirmation)
        await state.update_data(batch_sales=processed_sales)

        lines = [
            f"📋 **Ventas detectadas en la libreta ({len(processed_sales)})**\n━━━━━━━━━━━━━━━━━━━━"
        ]
        for idx, s in enumerate(processed_sales, 1):
            pm_tag = f"📒 Fiado ({s['customer_name'] or 'Sin cliente'})" if s["payment_method"] == "fiado" else ("📱 Transf." if s["payment_method"] == "transferencia" else "💵 Efectivo")
            stock_warning = " ⚠️ *Stock bajo o insuficiente*" if not s["has_stock"] else ""
            lines.append(
                f"{idx}. **{s['product_name']} ({s['presentation']})** x {s['quantity']}\n"
                f"   Subtotal: `{format_cop(s['subtotal'])}` · {pm_tag}{stock_warning}"
            )

        if unmatched_items:
            lines.append("━━━━━━━━━━━━━━━━━━━━")
            lines.append(f"⚠️ *No encontrados en inventario:* {', '.join(unmatched_items)}")

        lines.append("━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"**Total acumulado:** `{format_cop(total_batch)}`")
        lines.append("\n¿Deseas confirmar y asentar todas estas ventas en el sistema?")

        buttons = [
            [
                InlineKeyboardButton(text="✅ Confirmar y registrar todas", callback_data="vision:batch:confirm"),
            ],
            [
                InlineKeyboardButton(text="❌ Descartar lote", callback_data="vision:batch:cancel"),
            ]
        ]

        await wait_msg.edit_text(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
            parse_mode="Markdown",
        )

    except Exception as exc:
        logger.error("Error al procesar foto de ventas: %s", exc, exc_info=True)
        await wait_msg.edit_text(
            f"Ocurrió un error al analizar la fotografía: {exc}",
            parse_mode="Markdown",
        )


@nlp_router.message(BatchSaleVisionState.waiting_missing_quantities)
async def handle_batch_missing_quantity_input(
    message: types.Message,
    state: FSMContext,
) -> None:
    """Recibe la cantidad para un producto de la foto que no tenía número especificado."""
    raw_text = (message.text or "").strip()
    if not raw_text.isdigit() or int(raw_text) <= 0:
        await message.answer("⚠️ Por favor escribe un **número entero mayor a cero** para la cantidad:")
        return

    qty = int(raw_text)
    data = await state.get_data()
    batch_sales = data.get("batch_sales", [])
    missing_idx = data.get("current_missing_index")
    unmatched_items = data.get("unmatched_items", [])

    if missing_idx is None or missing_idx >= len(batch_sales):
        await message.answer("Ocurrió un problema con el lote de ventas. Por favor envía la foto nuevamente.")
        await state.clear()
        return

    # Asignar la cantidad y subtotal al producto correspondiente
    item = batch_sales[missing_idx]
    item["quantity"] = qty
    item["subtotal"] = item["unit_price"] * qty
    item["has_stock"] = (item["current_stock"] >= qty)

    # Verificar si aún quedan otros items con cantidad pendiente
    next_missing_idx = next((i for i, s in enumerate(batch_sales) if s.get("quantity") is None), None)

    if next_missing_idx is not None:
        next_item = batch_sales[next_missing_idx]
        await state.update_data(
            batch_sales=batch_sales,
            current_missing_index=next_missing_idx,
        )
        await message.answer(
            f"📝 **Cantidad requerida**\n\n"
            f"En la foto detecté: **{next_item['product_name']} ({next_item['presentation']})**"
            + (f" para **{next_item['customer_name']}** (Fiado)" if next_item['payment_method'] == 'fiado' else "")
            + f", pero **no tiene cantidad anotada**.\n\n"
            f"¿Cuántas unidades se vendieron? *(Stock disponible: {next_item['current_stock']})*\n"
            "Escribe el número entero:",
            parse_mode="Markdown",
        )
        return

    # Si todos los items tienen cantidad, pasar a confirmación del lote
    total_batch = sum(s["subtotal"] for s in batch_sales if s.get("subtotal"))
    await state.set_state(BatchSaleVisionState.waiting_confirmation)
    await state.update_data(batch_sales=batch_sales)

    lines = [
        f"📋 **Ventas detectadas en la libreta ({len(batch_sales)})**\n━━━━━━━━━━━━━━━━━━━━"
    ]
    for idx, s in enumerate(batch_sales, 1):
        pm_tag = f"📒 Fiado ({s['customer_name'] or 'Sin cliente'})" if s["payment_method"] == "fiado" else ("📱 Transf." if s["payment_method"] == "transferencia" else "💵 Efectivo")
        stock_warning = " ⚠️ *Stock bajo o insuficiente*" if not s["has_stock"] else ""
        lines.append(
            f"{idx}. **{s['product_name']} ({s['presentation']})** x {s['quantity']}\n"
            f"   Subtotal: `{format_cop(s['subtotal'])}` · {pm_tag}{stock_warning}"
        )

    if unmatched_items:
        lines.append("━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"⚠️ *No encontrados en inventario:* {', '.join(unmatched_items)}")

    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"**Total acumulado:** `{format_cop(total_batch)}`")
    lines.append("\n¿Deseas confirmar y asentar todas estas ventas en el sistema?")

    buttons = [
        [
            InlineKeyboardButton(text="✅ Confirmar y registrar todas", callback_data="vision:batch:confirm"),
        ],
        [
            InlineKeyboardButton(text="❌ Descartar lote", callback_data="vision:batch:cancel"),
        ]
    ]

    await message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="Markdown",
    )


@nlp_router.callback_query(BatchSaleVisionState.waiting_confirmation, F.data == "vision:batch:confirm")
async def handle_confirm_batch_sales(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Registra en base de datos el lote completo de ventas interpretadas desde la imagen."""
    await callback.answer()
    if not callback.message or not current_store or not current_user:
        return

    data = await state.get_data()
    batch_sales = data.get("batch_sales", [])
    if not batch_sales:
        await callback.message.answer("No hay ventas pendientes por confirmar.")
        await state.clear()
        return

    success_sales = []
    failed_sales = []

    for item in batch_sales:
        prod_id = item["product_id"]
        qty = item["quantity"]
        pm = item["payment_method"]
        cust_name = item.get("customer_name")

        customer_id = None
        if pm == "fiado":
            c_name = cust_name or "Cliente Vario"
            custs = await customer_service.search_customers(session, current_store.id, query_text=c_name, active_only=True)
            if custs:
                customer = custs[0]
            else:
                customer = await customer_service.create_customer(session, current_store.id, name=c_name)
            customer_id = customer.id

        try:
            sale = await sales_service.create_sale(
                session=session,
                store_id=current_store.id,
                user_id=current_user.id,
                items=[{"product_id": prod_id, "quantity": qty}],
                payment_method=pm,
                customer_id=customer_id,
            )
            success_sales.append(sale)
        except Exception as exc:
            logger.warning("Fallo al registrar item de libreta %s: %s", item["product_name"], exc)
            failed_sales.append((item["product_name"], str(exc)))

    await state.clear()

    total_registered = sum(s.total for s in success_sales)
    res_lines = [
        f"🎉 **¡Lote de ventas asentado con éxito!**\n\n"
        f"• Ventas registradas: **{len(success_sales)}**\n"
        f"• Total ingresado: `{format_cop(total_registered)}`\n"
        "• El inventario fue descontado y los fiados quedaron asignados a sus respectivos clientes."
    ]

    if failed_sales:
        res_lines.append("\n⚠️ *Ventas no procesadas por falta de stock:*")
        for p_name, err in failed_sales:
            res_lines.append(f"• {p_name}")

    menu_btn = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏠 Menú principal", callback_data="menu:back")],
        [InlineKeyboardButton(text="🛒 Registrar otra venta", callback_data="menu:sale")],
    ])

    await callback.message.answer(
        "\n".join(res_lines),
        reply_markup=menu_btn,
        parse_mode="Markdown",
    )


@nlp_router.callback_query(BatchSaleVisionState.waiting_confirmation, F.data == "vision:batch:cancel")
async def handle_cancel_batch_sales(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Descarta el lote de ventas interpretadas."""
    await callback.answer("Lote descartado")
    await state.clear()
    if callback.message:
        await callback.message.answer("❌ Lote de ventas descartado. No se realizó ningún registro ni cobro.")


async def _build_and_send_restock_order(
    message: types.Message,
    session: AsyncSession,
    current_store: Store,
    requested_products: list[dict],
) -> None:
    """Construye y envía una orden de reabastecimiento a partir de una lista de productos solicitados."""
    threshold = restock_service.get_low_stock_threshold(current_store.id)
    items = []
    not_found = []

    for entry in requested_products:
        req_name = (entry.get("product_name") or "").strip() if isinstance(entry, dict) else str(entry).strip()
        if not req_name:
            continue
        raw_qty = entry.get("quantity") if isinstance(entry, dict) else None
        req_qty = int(raw_qty) if raw_qty is not None and str(raw_qty).isdigit() and int(raw_qty) > 0 else None

        matches = await product_service.search_products(session, current_store.id, query_text=req_name)
        if not matches:
            not_found.append(req_name)
            continue

        exact = [p for p in matches if p.name.strip().lower() == req_name.lower()]
        p = exact[0] if exact else matches[0]
        order_qty = req_qty or max(10, (threshold - p.current_stock) + 5)
        items.append(
            restock_service.RestockItem(
                product_id=p.id,
                name=p.name,
                presentation=p.presentation,
                current_stock=p.current_stock,
                order_quantity=order_qty,
                unit_cost=p.cost or 0,
            )
        )

    if not items:
        await message.answer(
            f"❓ No encontré ninguno de los productos solicitados (*{', '.join(not_found)}*) en el inventario de tu tienda.\n\n"
            "Verifica los nombres o créalos primero antes de generar la orden.",
            parse_mode="Markdown",
        )
        return

    order = restock_service.create_or_update_restock_order(current_store.id, items)
    order_text, keyboard = render_restock_order_message(order)
    if not_found:
        order_text += f"\n\n⚠️ *No encontrados en inventario:* {', '.join(not_found)}"
    await message.answer(order_text, reply_markup=keyboard, parse_mode="Markdown")


@nlp_router.message(RestockOrderState.waiting_products)
async def handle_restock_products_input(
    message: types.Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Recibe la lista de productos a reabastecer cuando el usuario responde."""
    if not message.text or not current_store:
        return

    text = message.text.strip()
    if text.startswith("/"):
        return

    await state.clear()
    intent = parse_intent(f"reabastecer {text}")
    requested_products = (intent.get("params") or {}).get("products") or []

    if not requested_products:
        requested_products = [
            {"product_name": part.strip(), "quantity": None}
            for part in text.split(",")
            if part.strip()
        ]

    await _build_and_send_restock_order(message, session, current_store, requested_products)


# =====================================================================
# Mensajes principales de lenguaje natural
# =====================================================================

@nlp_router.message(StateFilter(None))
async def handle_nlp_message(
    message: types.Message,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Procesa comandos de texto libre cuando el usuario no está en un estado FSM activo."""
    if not message.text or message.text.startswith("/"):
        return

    # Validar que el usuario tenga una tienda registrada
    if not current_user or not current_store:
        await message.answer(
            "👋 ¡Bienvenido a **BarrioMarket**!\n\n"
            "Aún no tiene una tienda registrada. Por favor escriba /start para comenzar.",
            parse_mode="Markdown",
        )
        return

    # -----------------------------------------------------------------
    # Saludo Matutino Automático y Alerta de Stock Bajo (Primer mensaje)
    # -----------------------------------------------------------------
    now_bogota = datetime.now(BOGOTA_TZ)
    today_str = now_bogota.strftime("%Y-%m-%d")

    if restock_service.should_send_morning_greeting(current_store.id, today_str):
        restock_service.mark_morning_greeting_sent(current_store.id, today_str)
        threshold = restock_service.get_low_stock_threshold(current_store.id)
        low_prods = await get_low_stock_products_by_threshold(session, current_store.id, threshold)

        if low_prods:
            prod_lines = []
            for p in low_prods[:10]:
                status_emoji = "🔴 Agotado" if p.current_stock == 0 else f"🟡 {p.current_stock} uds"
                prod_lines.append(f"• **{p.name}** ({p.presentation}): {status_emoji}")

            restock_btn = [
                [
                    InlineKeyboardButton(
                        text="🛒 Generar orden de reabastecimiento",
                        callback_data="restock:generate"
                    )
                ]
            ]
            await message.answer(
                f"☀️ **¡Buenos días!** Espero que tengas una excelente jornada en **{current_store.name}**.\n\n"
                f"⚠️ **Atención:** Tienes **{len(low_prods)} producto(s)** bajos de stock (menos de `{threshold}` unidades):\n"
                + "\n".join(prod_lines) + "\n\n"
                "¿Deseas generar la orden de compra a tus proveedores ahora?",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=restock_btn),
                parse_mode="Markdown"
            )
        else:
            await message.answer(
                f"☀️ **¡Buenos días!** Espero que tengas un excelente y productivo día en **{current_store.name}**. 👋\n"
                f"*(Tu inventario se encuentra al día, no hay productos con stock menor a {threshold} unidades)*",
                parse_mode="Markdown"
            )

    text = message.text.strip()

    # Detección rápida de saludos básicos explícitos
    lower_text = text.lower()
    greetings = ["hola", "buenas", "buenos dias", "buenas tardes", "buenas noches", "hey", "saludos"]
    if any(lower_text == g or lower_text.startswith(g + " ") for g in greetings):
        await message.answer(
            f"¡Hola! Soy el asistente virtual de **{current_store.name}** 🏪\n\n"
            "Puedo ayudarte a gestionar tu tienda con lenguaje natural. Puedes decirme por ejemplo:\n"
            "• *\"Me llegaron 10 unidades de leche, agregarlos al inventario\"*\n"
            "• *\"Ver menú\"* para abrir las opciones principales\n"
            "• *\"Bajo en stock es cuando hay menos de 8 unidades\"*\n"
            "• *\"Generar orden de reabastecimiento\"*\n"
            "• *\"Registrar venta fiada\"* o *\"Vender 2 leches en efectivo\"*\n"
            "• *\"Crear cliente Don Jaime\"*\n"
            "• *\"¿Cuánto dinero hay en caja hoy?\"*",
            parse_mode="Markdown",
        )
        return

    # Interpretar y comparar con funcionalidades mediante Groq
    intent = parse_intent(text)
    action = intent.get("action", "unknown")
    params = intent.get("params", {}) or {}

    try:
        # -------------------------------------------------------------
        # 1. Ingresar stock / mercancía recibida (add_stock)
        # -------------------------------------------------------------
        if action == "add_stock":
            product_name = (params.get("product_name") or "").strip()
            qty_val = params.get("quantity")
            quantity = int(qty_val) if qty_val is not None and str(qty_val).isdigit() else 1
            reason = (params.get("reason") or "Compra de mercancía / Reabastecimiento").strip()

            if not product_name:
                await message.answer("¿De qué producto llegaron unidades? Por favor indícame el nombre y la cantidad.")
                return

            if quantity <= 0:
                quantity = 1

            products = await product_service.search_products(session, current_store.id, query_text=product_name)

            # Caso A: El producto no existe en el catálogo -> Preguntar si desea crearlo
            if not products:
                buttons = [
                    [
                        InlineKeyboardButton(
                            text="✅ Sí, crear producto",
                            callback_data=f"nlp_add_prod:{product_name[:30]}"
                        ),
                        InlineKeyboardButton(
                            text="❌ No",
                            callback_data="nlp_cancel_add"
                        )
                    ]
                ]
                keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
                await message.answer(
                    f"❓ El producto **'{product_name}'** aún no está registrado en el catálogo de tu tienda.\n\n"
                    "¿Deseas crearlo ahora mismo para ingresar las existencias?",
                    reply_markup=keyboard,
                    parse_mode="Markdown"
                )
                return

            # Caso B: Ambigüedad (múltiples productos que coinciden)
            exact_matches = [p for p in products if p.name.strip().lower() == product_name.strip().lower()]
            if len(products) > 1 and len(exact_matches) != 1:
                await state.clear()
                await state.update_data(
                    nlp_stock_quantity=quantity,
                    nlp_stock_reason=reason,
                )

                buttons = []
                for p in products[:8]:
                    btn_text = f"📦 {p.name} ({p.presentation}) · Stock actual: {p.current_stock}"
                    if len(btn_text) > 42:
                        btn_text = btn_text[:39] + "..."
                    buttons.append([
                        InlineKeyboardButton(
                            text=btn_text,
                            callback_data=f"nlp_sel_stock:{p.id}"
                        )
                    ])
                buttons.append([
                    InlineKeyboardButton(text="❌ Cancelar", callback_data="nlp_cancel_add")
                ])
                keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

                await message.answer(
                    f"🤔 Encontré **{len(products)} productos** relacionados con **'{product_name}'**.\n\n"
                    f"¿A cuál de ellos deseas sumarle las **{quantity} unidades** recibidas?",
                    reply_markup=keyboard,
                    parse_mode="Markdown"
                )
                return

            # Caso C: Coincidencia única o exacta
            product = exact_matches[0] if len(exact_matches) == 1 else products[0]

            updated_prod, _ = await product_service.register_inventory_movement(
                session=session,
                store_id=current_store.id,
                user_id=current_user.id,
                product_id=product.id,
                movement_type="entrada",
                quantity=quantity,
                reason=reason,
            )

            await message.answer(
                f"📥 **¡Inventario actualizado con éxito!** 📦\n\n"
                f"• Producto: **{updated_prod.name}** ({updated_prod.presentation})\n"
                f"• Unidades ingresadas: `+{quantity}`\n"
                f"• Stock total actual: `{updated_prod.current_stock}` unidades\n"
                f"• Motivo: {reason}",
                parse_mode="Markdown"
            )
            return

        # -------------------------------------------------------------
        # 2. Configurar umbral de stock bajo
        # -------------------------------------------------------------
        elif action == "configure_low_stock_threshold":
            threshold_val = params.get("threshold")
            if threshold_val is not None and str(threshold_val).isdigit():
                new_threshold = int(threshold_val)
                set_val = restock_service.set_low_stock_threshold(current_store.id, new_threshold)
                await message.answer(
                    f"⚙️ **Umbral de stock actualizado**\n\n"
                    f"A partir de ahora, un producto se considerará **bajo en stock** cuando tenga **menos de {set_val} unidades**.\n\n"
                    "Puedes pedirme *\"Generar orden de reabastecimiento\"* en cualquier momento para revisar los productos que cumplan esta condición.",
                    parse_mode="Markdown"
                )
                return
            else:
                await message.answer(
                    "Por favor especifica un número entero válido para el umbral.\n"
                    "Ejemplo: *\"Bajo en stock es cuando hay menos de 8 unidades\"*."
                )
                return

        # -------------------------------------------------------------
        # 3. Generar o solicitar orden de reabastecimiento
        # -------------------------------------------------------------
        elif action == "request_restock_order":
            requested_products = params.get("products") or []
            if not requested_products:
                await state.set_state(RestockOrderState.waiting_products)
                await message.answer(
                    "📦 **Nueva Orden de Reabastecimiento**\n\n"
                    "¿Qué productos deseas reabastecer?\n"
                    "Escríbelos separados por coma (puedes incluir cantidades opcionalmente).\n\n"
                    "*Ejemplo:* `arroz roa, leche colanta, 10 de aceite`\n"
                    "*(O escribe /cancelar para salir)*",
                    parse_mode="Markdown",
                )
                return

            await _build_and_send_restock_order(message, session, current_store, requested_products)
            return

        # -------------------------------------------------------------
        # 4. Mostrar Menú Principal (show_menu)
        # -------------------------------------------------------------
        elif action == "show_menu":
            await state.clear()
            await message.answer(
                f"📋 **Menú Principal - {current_store.name}**\n\n"
                "Seleccione la opción que desea gestionar:",
                reply_markup=get_main_menu_keyboard(),
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # 5. Iniciar Flujo de Venta (start_sale_flow)
        # -------------------------------------------------------------
        elif action == "start_sale_flow":
            await state.clear()
            payment_method = params.get("payment_method")
            cart = []
            await state.update_data(cart=cart)
            if payment_method == "fiado":
                await state.update_data(default_payment_method="fiado")

            await state.set_state(SaleCartState.waiting_product_search)

            intro = "📒 **Registrar Venta Fiada**" if payment_method == "fiado" else "🛒 **Registrar Venta**"
            await message.answer(
                f"{intro}\n\n"
                "Escriba el **nombre del producto** que desea vender\n"
                "(ejemplo: *arroz*, *leche*, *aceite*):",
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # 6. Registrar venta directa con productos (register_sale)
        # Sigue exactamente el flujo estándar de ventas del sistema (sales.py):
        # 1. Busca el producto en el catálogo.
        # 2. Si no existe -> Opción para crearlo guiado.
        # 3. Si hay ambigüedad -> Botones para seleccionar presentación/marca.
        # 4. Si NO se indicó cantidad -> Pregunta cuántas unidades desea vender (prompt_quantity_for_product).
        # 5. Si SÍ se indicó cantidad -> Valida stock y agrega al carrito (add_item_to_cart_and_show),
        #    permitiendo al usuario continuar con el flujo estándar (agregar más productos, modificar carrito,
        #    seleccionar medio de pago y confirmar con revisión).
        # -------------------------------------------------------------
        elif action == "register_sale":
            product_name = (params.get("product_name") or "").strip()
            raw_qty = params.get("quantity")
            quantity = int(raw_qty) if raw_qty is not None and int(raw_qty) > 0 else None
            payment_method = (params.get("payment_method") or "efectivo").lower()
            customer_name = (params.get("customer_name") or "").strip()

            await state.clear()
            await state.update_data(
                cart=[],
                nlp_quantity=quantity,
                nlp_payment_method=payment_method,
                nlp_customer_name=customer_name,
            )

            if not product_name:
                await state.set_state(SaleCartState.waiting_product_search)
                await message.answer(
                    "🛒 Escriba el **nombre del producto** que desea vender (ej. *arroz*, *leche*):",
                    parse_mode="Markdown",
                )
                return

            products = await product_service.search_products(session, current_store.id, query_text=product_name)

            # Caso A: El producto no existe en el catálogo -> Preguntar si desea añadirlo
            if not products:
                buttons = [
                    [
                        InlineKeyboardButton(
                            text="✅ Sí, añadir al inventario",
                            callback_data=f"nlp_add_prod:{product_name[:30]}"
                        ),
                        InlineKeyboardButton(
                            text="❌ No",
                            callback_data="nlp_cancel_add"
                        )
                    ]
                ]
                keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
                await message.answer(
                    f"❓ El producto **'{product_name}'** no existe en el inventario de tu tienda.\n\n"
                    "¿Deseas añadirlo ahora mismo al catálogo?",
                    reply_markup=keyboard,
                    parse_mode="Markdown"
                )
                return

            # Caso B: Hay MÚLTIPLES coincidencias (ambigüedad de marca o presentación)
            exact_matches = [p for p in products if p.name.strip().lower() == product_name.strip().lower()]
            if len(products) > 1 and len(exact_matches) != 1:
                buttons = []
                for p in products[:8]:
                    stock_icon = "🟢" if p.current_stock > p.min_stock else ("🟡" if p.current_stock > 0 else "🔴 Agotado")
                    btn_text = f"{stock_icon} {p.name} ({p.presentation}) · {format_cop(p.price)}"
                    if len(btn_text) > 42:
                        btn_text = btn_text[:39] + "..."
                    buttons.append([
                        InlineKeyboardButton(
                            text=btn_text,
                            callback_data=f"nlp_sel_prod:{p.id}"
                        )
                    ])

                buttons.append([
                    InlineKeyboardButton(text="❌ Cancelar venta", callback_data="cart:cancel_sale")
                ])
                keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

                qty_str = f" (x {quantity} unid.)" if quantity else ""
                await message.answer(
                    f"🤔 Encontré **{len(products)} productos** relacionados con **'{product_name}'**.\n\n"
                    f"Seleccione la presentación que desea vender{qty_str}:",
                    reply_markup=keyboard,
                    parse_mode="Markdown",
                )
                return

            # Caso C: Coincidencia única o exacta
            product = exact_matches[0] if len(exact_matches) == 1 else products[0]

            if product.current_stock <= 0:
                await message.answer(
                    f"❌ El producto **{product.name} ({product.presentation})** está **agotado** (0 unidades disponibles).\n\n"
                    "Escriba otro producto para continuar:",
                    parse_mode="Markdown",
                )
                await state.set_state(SaleCartState.waiting_product_search)
                return

            # Si el usuario NO indicó cantidad explícita (ej. 'vender arroz')
            if not quantity:
                await prompt_quantity_for_product(message, state, product)
                return

            # Si el usuario SÍ indicó cantidad (ej. 'vender 2 arroces')
            if quantity > product.current_stock:
                await state.update_data(
                    selected_product_id=product.id,
                    selected_product_name=product.name,
                    selected_product_pres=product.presentation,
                    selected_product_price=product.price,
                    selected_product_stock=product.current_stock,
                    pending_requested_qty=quantity,
                )
                await state.set_state(SaleCartState.handling_stock_insufficient)
                await message.answer(
                    f"⚠️ **Stock insuficiente**\n\n"
                    f"Usted pidió **{quantity}** unidades de **{product.name} ({product.presentation})**, pero solo tiene **{product.current_stock}** disponibles en inventario.\n\n"
                    "¿Qué desea hacer?",
                    reply_markup=get_stock_insufficient_keyboard(product.id, product.current_stock),
                    parse_mode="Markdown",
                )
                return

            # Stock disponible suficiente -> Actualizar estado y avanzar inteligentemente
            await state.update_data(
                selected_product_id=product.id,
                selected_product_name=product.name,
                selected_product_pres=product.presentation,
                selected_product_price=product.price,
                selected_product_stock=product.current_stock,
            )
            await proceed_nlp_sale_flow(
                target=message,
                session=session,
                current_store=current_store,
                state=state,
                product=product,
                quantity=quantity,
                payment_method=payment_method,
                customer_name=customer_name,
            )
            return

        # -------------------------------------------------------------
        # 7. Crear Cliente (create_customer)
        # -------------------------------------------------------------
        elif action == "create_customer":
            name = (params.get("name") or "").strip()
            doc = (params.get("document_id") or "").strip() or None
            phone = (params.get("phone") or "").strip() or None

            if not name or len(name) < 2:
                await state.clear()
                await state.set_state(CustomerCreateState.waiting_name)
                await message.answer(
                    "👤 **Nuevo Cliente**\n\n"
                    "Por favor escriba el **nombre completo** del cliente que desea registrar:",
                    parse_mode="Markdown",
                )
                return

            try:
                new_cust = await customer_service.create_customer(
                    session=session,
                    store_id=current_store.id,
                    name=name,
                    document_id=doc,
                    phone=phone,
                )
                details = []
                if new_cust.document_id:
                    details.append(f"• Cédula: `{new_cust.document_id}`")
                if new_cust.phone:
                    details.append(f"• Teléfono: `{new_cust.phone}`")
                details_text = "\n" + "\n".join(details) if details else ""

                await message.answer(
                    f"✅ **¡Cliente registrado con éxito!** 👥\n\n"
                    f"• Nombre: **{new_cust.name}**{details_text}\n\n"
                    "Ya puedes registrarle compras fiadas o consultar su estado de cuenta.",
                    parse_mode="Markdown",
                )
                return
            except customer_service.DuplicateCustomerError as e:
                await message.answer(f"⚠️ {e}")
                return

        # -------------------------------------------------------------
        # 8. Listar / Buscar Clientes (list_customers)
        # -------------------------------------------------------------
        elif action == "list_customers":
            search_query = params.get("search")
            customers = await customer_service.search_customers(
                session, current_store.id, query_text=search_query, active_only=True, limit=15
            )
            if not customers:
                if search_query:
                    await message.answer(f"👥 No encontré clientes que coincidan con **'{search_query}'**.")
                else:
                    await message.answer(
                        "👥 Aún no tienes clientes registrados.\n"
                        "Puedes registrar uno diciendo: *\"Crear cliente Don Pedro\"*.",
                        parse_mode="Markdown"
                    )
                return

            header = f"👥 **Clientes encontrados ({len(customers)}):**\n" if search_query else "👥 **Clientes activos:**\n"
            lines = [header]
            for c in customers:
                doc_part = f" (C.C. {c.document_id})" if c.document_id else ""
                lines.append(f"• **{c.name}**{doc_part}")
            await message.answer("\n".join(lines), parse_mode="Markdown")
            return

        # -------------------------------------------------------------
        # 9. Consultar inventario / productos (list_products)
        # -------------------------------------------------------------
        elif action == "list_products":
            search_query = params.get("search")
            products = await product_service.search_products(
                session, current_store.id, query_text=search_query, limit=15
            )
            if not products:
                if search_query:
                    await message.answer(
                        f"📦 No encontré productos que coincidan con **'{search_query}'**.\n\n"
                        f"Puedes decirme *\"Crear producto {search_query} a [precio]\"* para agregarlo.",
                        parse_mode="Markdown"
                    )
                else:
                    await message.answer(
                        "📦 El inventario de tu tienda está actualmente vacío.\n\n"
                        "Puedes crear tu primer producto diciendo por ejemplo:\n"
                        "• *\"Crear producto Arroz Diana a 2500 con 30 unidades\"*\n"
                        "• *\"Añadir leche a 3800\"*",
                        parse_mode="Markdown"
                    )
                return

            header = f"📦 **Productos encontrados ({len(products)}):**\n" if search_query else "📦 **Inventario actual:**\n"
            lines = [header]
            for p in products:
                stock_icon = "🟢" if p.current_stock > p.min_stock else ("🟡" if p.current_stock > 0 else "🔴")
                lines.append(
                    f"{stock_icon} **{p.name}** ({p.presentation}): {format_cop(p.price)} · Stock: `{p.current_stock}`"
                )
            await message.answer("\n".join(lines), parse_mode="Markdown")
            return

        # -------------------------------------------------------------
        # 10. Crear / Añadir producto al catálogo (add_product)
        # -------------------------------------------------------------
        elif action == "add_product":
            name = (params.get("name") or "").strip()
            price_val = params.get("price")
            price = int(price_val) if price_val is not None and str(price_val).isdigit() else 0
            cost = int(params.get("cost") or 0)
            stock = int(params.get("stock") or 0)
            category = (params.get("category") or "General").strip()
            presentation = (params.get("presentation") or "Unidad").strip()

            if not name:
                await state.clear()
                await state.set_state(ProductCreateState.waiting_name)
                await message.answer(
                    "📦 **Crear Nuevo Producto**\n\n"
                    "Por favor escriba el **nombre del producto** que desea agregar:",
                    parse_mode="Markdown",
                )
                return

            if price <= 0:
                await state.clear()
                await state.update_data(name=name)
                await state.set_state(ProductCreateState.waiting_category)
                await message.answer(
                    f"➕ **Creando producto: {name}**\n\n"
                    "Selecciona la categoría del producto o escribe una:",
                    reply_markup=get_categories_keyboard(),
                    parse_mode="Markdown",
                )
                return

            try:
                prod, _ = await product_service.create_product(
                    session=session,
                    store_id=current_store.id,
                    user_id=current_user.id,
                    name=name,
                    category=category,
                    presentation=presentation,
                    cost=cost,
                    price=price,
                    initial_stock=stock,
                    min_stock=2,
                )

                await message.answer(
                    f"✅ **¡Producto creado exitosamente en el inventario!** 📦\n\n"
                    f"• Nombre: **{prod.name}** ({prod.presentation})\n"
                    f"• Precio de venta: `{format_cop(prod.price)}`\n"
                    f"• Stock inicial: `{prod.current_stock}` unidades\n"
                    f"• Categoría: {prod.category}\n\n"
                    "¡Ya puedes registrar ventas de este producto!",
                    parse_mode="Markdown",
                )
                return
            except product_service.DuplicateProductError:
                await message.answer(
                    f"⚠️ Ya existe un producto activo llamado **'{name}'** con presentación **'{presentation}'** en tu inventario."
                )
                return

        # -------------------------------------------------------------
        # 11. Consultar balance / dinero en caja (get_balance)
        # -------------------------------------------------------------
        elif action == "get_balance":
            period_code = (params.get("period") or "hoy").lower()
            start_utc, end_utc, label = report_service.get_period_bounds(period_code)

            fin = await report_service.get_financial_summary(session, current_store.id, start_utc, end_utc)
            debt = await credit_service.get_store_debt_summary(session, current_store.id)

            await message.answer(
                f"📊 **Balance Financiero - {label}**\n━━━━━━━━━━━━━━━━━━━━\n"
                f"• **Total Vendido:** `{format_cop(fin['ventas_totales'])}` ({fin['cantidad_ventas']} ventas)\n"
                f"• **Dinero Real Recibido:** `{format_cop(fin['total_ingresos_reales'])}`\n"
                f"  - Por ventas contado: `{format_cop(fin['ventas_contado_efectivo'] + fin['ventas_contado_transferencia'])}`\n"
                f"  - Por abonos a deudas: `{format_cop(fin['total_abonos'])}`\n"
                f"• **Gastos Operativos:** `{format_cop(fin['total_gastos'])}`\n"
                f"• **Balance Neto (Caja):** `{format_cop(fin['balance_neto'])}`\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📒 **Cartera Fiados por Cobrar:** `{format_cop(debt['saldo_total_pendiente'])}`",
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # 12. Registrar gasto (register_expense)
        # -------------------------------------------------------------
        elif action == "register_expense":
            concept = (params.get("concept") or "").strip()
            amount_val = params.get("amount")
            amount = int(amount_val) if amount_val is not None and str(amount_val).isdigit() else 0
            category = (params.get("category") or "Otros").strip()
            payment_method = (params.get("payment_method") or "efectivo").lower()

            if not concept or amount <= 0:
                await state.clear()
                if concept:
                    await state.update_data(concept=concept)
                    await state.set_state(ExpenseCreateState.waiting_category)
                    await message.answer(
                        f"💸 **Registrar Gasto: {concept}**\n\n"
                        "Seleccione la categoría del gasto:",
                        reply_markup=get_expense_categories_keyboard(),
                        parse_mode="Markdown",
                    )
                else:
                    await state.set_state(ExpenseCreateState.waiting_concept)
                    await message.answer(
                        "💸 **Registrar Gasto del Negocio**\n\n"
                        "¿En qué se gastó el dinero? Ingrese el concepto (ejemplo: *bolsas plásticas*, *recibo luz*):",
                        parse_mode="Markdown",
                    )
                return

            if payment_method not in ("efectivo", "transferencia"):
                payment_method = "efectivo"

            valid_categories = expense_service.EXPENSE_CATEGORIES
            matched_cat = next((c for c in valid_categories if c.lower() == category.lower()), "Otros")

            expense = await expense_service.create_expense(
                session=session,
                store_id=current_store.id,
                user_id=current_user.id,
                concept=concept,
                category=matched_cat,
                amount=amount,
                payment_method=payment_method,
            )

            await message.answer(
                f"💸 **Gasto Registrado**\n\n"
                f"• Concepto: **{expense.concept}**\n"
                f"• Monto: `{format_cop(expense.amount)}`\n"
                f"• Categoría: {expense.category}\n"
                f"• Pagado con: {payment_method.capitalize()}\n\n"
                "Se registró la salida de dinero de caja.",
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # 13. Consultar fiados / deudas (get_debts)
        # -------------------------------------------------------------
        elif action == "get_debts":
            customer_name = (params.get("customer_name") or "").strip()
            if customer_name:
                customers = await customer_service.search_customers(
                    session, current_store.id, query_text=customer_name, active_only=True
                )
                if not customers:
                    await message.answer(f"No encontré ningún cliente llamado **'{customer_name}'**.")
                    return

                customer = customers[0]
                summary = await customer_service.get_customer_financial_summary(session, current_store.id, customer.id)
                saldo = summary["saldo_pendiente"]

                if saldo > 0:
                    await message.answer(
                        f"👤 **Estado de cuenta: {customer.name}**\n\n"
                        f"• Saldo pendiente por pagar: `{format_cop(saldo)}`\n"
                        f"• Deudas activas: {summary['deudas_pendientes_count']}",
                        parse_mode="Markdown",
                    )
                else:
                    await message.answer(f"👤 **{customer.name}** está al día y no tiene deudas pendientes.")
                return

            debt_summary = await credit_service.get_store_debt_summary(session, current_store.id)
            saldo_total = debt_summary["saldo_total_pendiente"]
            count = debt_summary["deudas_pendientes_count"]

            await message.answer(
                f"📒 **Resumen de Fiados de {current_store.name}**\n\n"
                f"• Total pendiente por cobrar: `{format_cop(saldo_total)}`\n"
                f"• Cantidad de deudas activas: {count}\n\n"
                "Para consultar el saldo de un cliente di: *\"Cuánto me debe Don Pedro\"*.",
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # 14. Registrar abono a deuda (register_payment)
        # -------------------------------------------------------------
        elif action == "register_payment":
            customer_name = (params.get("customer_name") or "").strip()
            amount_val = params.get("amount")
            amount = int(amount_val) if amount_val is not None and str(amount_val).isdigit() else 0
            payment_method = (params.get("payment_method") or "efectivo").lower()

            if not customer_name or amount <= 0:
                await message.answer(
                    "💵 Para registrar un abono necesito el nombre del cliente y el monto.\n"
                    "Ejemplo: *\"Don Pedro abona 20.000 en efectivo\"*."
                )
                return

            if payment_method not in ("efectivo", "transferencia"):
                payment_method = "efectivo"

            customers = await customer_service.search_customers(
                session, current_store.id, query_text=customer_name, active_only=True
            )
            if not customers:
                await message.answer(f"No encontré clientes con el nombre **'{customer_name}'**.")
                return

            customer = customers[0]
            debts = await credit_service.get_customer_debts(session, current_store.id, customer.id, status="pendiente")
            if not debts:
                await message.answer(f"👤 **{customer.name}** no tiene deudas pendientes activas.")
                return

            debt_to_pay = debts[-1]
            payment, updated_debt, new_bal = await credit_service.register_payment(
                session=session,
                store_id=current_store.id,
                user_id=current_user.id,
                receivable_id=debt_to_pay.id,
                amount=min(amount, debt_to_pay.pending_balance),
                payment_method=payment_method,
            )

            await message.answer(
                f"💰 **¡Abono registrado con éxito!**\n\n"
                f"• Cliente: **{customer.name}**\n"
                f"• Monto abonado: `{format_cop(payment.amount)}`\n"
                f"• Medio de pago: {payment_method.capitalize()}\n"
                f"• Saldo restante de la cuenta: `{format_cop(new_bal)}`\n\n"
                "El dinero ingresó a caja y se actualizó la deuda.",
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # 15. Ayuda (help)
        # -------------------------------------------------------------
        elif action == "help":
            await message.answer(
                "🤖 **Asistente de BarrioMarket**\n\n"
                "Comprendo y ejecuto las siguientes acciones de tu negocio:\n\n"
                "📦 **Inventario y Reabastecimiento:**\n"
                "• *\"Me llegaron 10 unidades de leche marca alpina, agregarlos al inventario\"*\n"
                "• *\"Bajo en stock es cuando hay menos de 8 unidades\"*\n"
                "• *\"Generar orden de reabastecimiento\"*\n"
                "• *\"Crear producto Arroz Diana a 2500 con 20 unidades\"*\n"
                "• *\"Consultar inventario\"* o *\"Buscar aceite\"*\n\n"
                "📋 **Navegación:**\n"
                "• *\"Ver menú\"* o *\"Menú principal\"*\n\n"
                "🛒 **Ventas:**\n"
                "• *\"Registrar venta fiada\"* o *\"Vender fiado\"*\n"
                "• *\"Vender 2 paquetes de café en efectivo\"*\n"
                "• *\"Fiar 3 gaseosas a Doña Maria\"*\n\n"
                "👥 **Clientes:**\n"
                "• *\"Crear cliente Don Pedro\"*\n"
                "• *\"Ver clientes\"*\n\n"
                "💵 **Caja y Gastos:**\n"
                "• *\"¿Cuánto dinero hay en caja hoy?\"*\n"
                "• *\"Registrar gasto de 20.000 en arriendo\"*\n\n"
                "📒 **Fiados y Abonos:**\n"
                "• *\"¿Quién me debe?\"*\n"
                "• *\"Cuánto me debe Doña Maria\"*\n"
                "• *\"Abonar 15.000 de Doña Maria en efectivo\"*",
                parse_mode="Markdown",
            )
            return

        # -------------------------------------------------------------
        # Caso desconocido o fuera de contexto
        # -------------------------------------------------------------
        else:
            await message.answer(
                "🤖 Disculpa, no comprendí bien esa solicitud o está fuera de las funciones de la tienda.\n\n"
                "Prueba con opciones como:\n"
                "• *\"Me llegaron 10 bolsas de leche, agregarlas al inventario\"*\n"
                "• *\"Ver menú\"*\n"
                "• *\"Generar orden de reabastecimiento\"*\n"
                "• *\"Bajo en stock es cuando hay menos de 5 unidades\"*\n"
                "• *\"Registrar venta fiada\"*\n"
                "• *\"Crear cliente Don Jaime\"*\n"
                "• *\"Crear producto Leche a 3500 con 10 unidades\"*\n"
                "• *\"Consultar inventario\"*\n"
                "• *\"Cuánto dinero hay en caja hoy\"*\n\n"
                "O escribe **/menu** para ver los botones principales.",
                parse_mode="Markdown",
            )

    except sales_service.InsufficientStockSaleError as e:
        await message.answer(f"⚠️ **Stock insuficiente:** {e}", parse_mode="Markdown")
    except credit_service.PaymentExceedsBalanceError as e:
        await message.answer(f"⚠️ **Error en abono:** {e}", parse_mode="Markdown")
    except Exception as exc:
        logger.error("Error al procesar acción NLP: %s", exc, exc_info=True)
        await message.answer(f"⚠️ Ocurrió un error al procesar la solicitud: {exc}")
