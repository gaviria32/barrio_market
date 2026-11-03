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
from app.bot.states.sales import SaleCartState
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


@nlp_router.callback_query(F.data.startswith("nlp_sel_prod:"))
async def handle_nlp_product_selected(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Procesa la selección de producto cuando hubo ambigüedad en venta (múltiples opciones)."""
    await callback.answer()
    if not callback.message or not current_store or not current_user:
        return

    product_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    quantity = int(data.get("nlp_quantity", 1))
    payment_method = data.get("nlp_payment_method", "efectivo")
    customer_name = data.get("nlp_customer_name")

    product = await product_service.get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("El producto seleccionado ya no está disponible.")
        await state.clear()
        return

    customer_id = None
    if payment_method == "fiado":
        if not customer_name:
            await callback.message.answer(
                "📒 Para registrar una venta fiada necesito saber a quién se la fías.\n"
                "Por ejemplo: *\"Fiar a Don Pedro\"*."
            )
            await state.clear()
            return

        customers = await customer_service.search_customers(
            session, current_store.id, query_text=customer_name, active_only=True
        )
        if customers:
            customer = customers[0]
        else:
            customer = await customer_service.create_customer(session, current_store.id, name=customer_name)
        customer_id = customer.id

    try:
        items_payload = [{"product_id": product.id, "quantity": quantity}]
        sale = await sales_service.create_sale(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            items=items_payload,
            payment_method=payment_method,
            customer_id=customer_id,
        )
        await state.clear()

        if payment_method == "fiado":
            await callback.message.answer(
                f"✅ **¡Venta fiada registrada!** 📒\n\n"
                f"• Venta: `{sale.invoice_code}`\n"
                f"• Cliente: **{customer_name}**\n"
                f"• Producto: {product.name} ({product.presentation}) x {quantity}\n"
                f"• Total fiado: `{format_cop(sale.total)}`\n\n"
                f"Se descontó del inventario y se sumó a la deuda de {customer_name}.",
                parse_mode="Markdown",
            )
        else:
            pm_text = "Efectivo" if payment_method == "efectivo" else "Transferencia"
            await callback.message.answer(
                f"✅ **¡Venta registrada con éxito!** 🎉\n\n"
                f"• Venta: `{sale.invoice_code}`\n"
                f"• Producto: {product.name} ({product.presentation}) x {quantity}\n"
                f"• Total: `{format_cop(sale.total)}`\n"
                f"• Medio de pago: {pm_text}\n"
                f"• Stock restante: {product.current_stock} unidades",
                parse_mode="Markdown",
            )
    except sales_service.InsufficientStockSaleError as e:
        await callback.message.answer(f"⚠️ **Stock insuficiente:** {e}", parse_mode="Markdown")
        await state.clear()
    except Exception as exc:
        logger.error("Error al procesar venta tras desambiguación: %s", exc, exc_info=True)
        await callback.message.answer(f"⚠️ Error al registrar la venta: {exc}")
        await state.clear()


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
            threshold = restock_service.get_low_stock_threshold(current_store.id)
            low_prods = await get_low_stock_products_by_threshold(session, current_store.id, threshold)

            if not low_prods:
                await message.answer(
                    f"🎉 ¡Todo en orden! Actualmente no tienes productos con menos de `{threshold}` unidades en inventario.\n\n"
                    "Si deseas cambiar el umbral de alerta, di por ejemplo: *\"Bajo en stock es cuando hay menos de 15 unidades\"*.",
                    parse_mode="Markdown"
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
            order_text, keyboard = render_restock_order_message(order)
            await message.answer(order_text, reply_markup=keyboard, parse_mode="Markdown")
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
        # -------------------------------------------------------------
        elif action == "register_sale":
            product_name = (params.get("product_name") or "").strip()
            quantity = int(params.get("quantity") or 1)
            payment_method = (params.get("payment_method") or "efectivo").lower()
            customer_name = (params.get("customer_name") or "").strip()

            if not product_name:
                await state.clear()
                await state.update_data(cart=[])
                await state.set_state(SaleCartState.waiting_product_search)
                await message.answer(
                    "🛒 Escriba el **nombre del producto** que desea vender (ej. *arroz*, *leche*):",
                    parse_mode="Markdown",
                )
                return

            if quantity <= 0:
                quantity = 1

            if payment_method not in ("efectivo", "transferencia", "fiado"):
                payment_method = "efectivo"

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
                await state.clear()
                await state.update_data(
                    nlp_quantity=quantity,
                    nlp_payment_method=payment_method,
                    nlp_customer_name=customer_name,
                )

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
                    InlineKeyboardButton(text="❌ Cancelar", callback_data="nlp_cancel_add")
                ])
                keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

                await message.answer(
                    f"🤔 Encontré **{len(products)} productos** relacionados con **'{product_name}'**.\n\n"
                    f"¿Cuál de ellos deseas vender (x {quantity} unid.)?",
                    reply_markup=keyboard,
                    parse_mode="Markdown",
                )
                return

            # Caso C: Coincidencia única o exacta
            product = exact_matches[0] if len(exact_matches) == 1 else products[0]

            customer_id = None
            if payment_method == "fiado":
                if not customer_name:
                    await message.answer(
                        "📒 Para registrar una venta fiada necesito saber a quién se la fías.\n"
                        "Por ejemplo: *\"Fiar 2 arroces a Don Pedro\"*."
                    )
                    return

                customers = await customer_service.search_customers(
                    session, current_store.id, query_text=customer_name, active_only=True
                )
                if customers:
                    customer = customers[0]
                else:
                    customer = await customer_service.create_customer(session, current_store.id, name=customer_name)
                customer_id = customer.id

            items_payload = [{"product_id": product.id, "quantity": quantity}]
            sale = await sales_service.create_sale(
                session=session,
                store_id=current_store.id,
                user_id=current_user.id,
                items=items_payload,
                payment_method=payment_method,
                customer_id=customer_id,
            )

            if payment_method == "fiado":
                await message.answer(
                    f"✅ **¡Venta fiada registrada!** 📒\n\n"
                    f"• Venta: `{sale.invoice_code}`\n"
                    f"• Cliente: **{customer_name}**\n"
                    f"• Producto: {product.name} ({product.presentation}) x {quantity}\n"
                    f"• Total fiado: `{format_cop(sale.total)}`\n\n"
                    f"Se descontó del inventario y se sumó a la deuda de {customer_name}.",
                    parse_mode="Markdown",
                )
            else:
                pm_text = "Efectivo" if payment_method == "efectivo" else "Transferencia"
                await message.answer(
                    f"✅ **¡Venta registrada con éxito!** 🎉\n\n"
                    f"• Venta: `{sale.invoice_code}`\n"
                    f"• Producto: {product.name} ({product.presentation}) x {quantity}\n"
                    f"• Total: `{format_cop(sale.total)}`\n"
                    f"• Medio de pago: {pm_text}\n"
                    f"• Stock restante: {product.current_stock} unidades",
                    parse_mode="Markdown",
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
