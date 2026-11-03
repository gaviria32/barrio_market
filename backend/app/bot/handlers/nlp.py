"""Controlador de lenguaje natural para el asistente de BarrioMarket.

Este módulo recibe los mensajes de texto enviados por el usuario,
los analiza con Groq LLM mediante ``parse_intent`` y ejecuta
la operación correspondiente en la base de datos de manera segura y transaccional.
Incluye creación guiada de productos y sugerencia de añadir al catálogo cuando un producto
no existe al intentar venderlo.
"""

import logging
from aiogram import F, Router, types
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.inventory import get_categories_keyboard
from app.bot.states.inventory import ProductCreateState
from app.models.store import Store
from app.models.user import User
from app.services import (
    credit_service,
    customer_service,
    expense_service,
    product_service,
    report_service,
    sales_service,
)
from app.utils.currency import format_cop
from app.utils.nlp_parser import parse_intent

logger = logging.getLogger(__name__)

nlp_router = Router(name="nlp")


# =====================================================================
# Callbacks para creación de producto asistida desde NLP
# =====================================================================

@nlp_router.callback_query(F.data.startswith("nlp_add_prod:"))
async def handle_nlp_add_product_prompt(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    """Inicia el flujo de creación de producto con el nombre prellenado desde el intento de venta."""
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
    """Cancela la creación del producto."""
    await callback.answer("Creación cancelada")
    await state.clear()
    if callback.message:
        await callback.message.answer("Entendido. No se añadió ningún producto.")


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

    text = message.text.strip()

    # Detección rápida de saludos básicos sin consumir API
    lower_text = text.lower()
    greetings = ["hola", "buenas", "buenos dias", "buenas tardes", "buenas noches", "hey", "saludos"]
    if any(lower_text == g or lower_text.startswith(g + " ") for g in greetings):
        await message.answer(
            f"¡Hola! Soy el asistente virtual de **{current_store.name}** 🏪\n\n"
            "Puedo ayudarte a gestionar tu tienda con lenguaje natural. Puedes decirme por ejemplo:\n"
            "• *\"Crear producto Leche Entera a 3500 con 20 unidades\"*\n"
            "• *\"Vender 2 bolsas de leche en efectivo\"*\n"
            "• *\"Fiar 3 libras de arroz a Don Pedro\"*\n"
            "• *\"Consultar inventario\"* o *\"Buscar arroz\"*\n"
            "• *\"Registrar gasto de 15.000 en transporte\"*\n"
            "• *\"Abonar 20.000 de Don Pedro en efectivo\"*\n"
            "• *\"¿Cuánto dinero hay en caja hoy?\"*\n"
            "• *\"Ver fiados pendientes\"*",
            parse_mode="Markdown",
        )
        return

    # Interpretar con Groq
    intent = parse_intent(text)
    action = intent.get("action", "unknown")
    params = intent.get("params", {}) or {}

    try:
        # -------------------------------------------------------------
        # 1. Registrar venta
        # -------------------------------------------------------------
        if action == "register_sale":
            product_name = (params.get("product_name") or "").strip()
            quantity = int(params.get("quantity") or 1)
            payment_method = (params.get("payment_method") or "efectivo").lower()
            customer_name = (params.get("customer_name") or "").strip()

            if not product_name:
                await message.answer("¿Qué producto deseas vender? Por favor indícame el nombre y la cantidad.")
                return

            if quantity <= 0:
                quantity = 1

            if payment_method not in ("efectivo", "transferencia", "fiado"):
                payment_method = "efectivo"

            # Buscar producto en la tienda
            products = await product_service.search_products(session, current_store.id, query_text=product_name)
            
            # SI EL PRODUCTO NO EXISTE EN EL INVENTARIO:
            # Preguntar con botones interactivos si desea añadirlo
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

            product = products[0]

            # Si es fiado, asociar o crear cliente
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

            # Ejecutar venta atómica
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
        # 2. Consultar / Listar productos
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
                        "Puedes decirme *\"Crear producto {search_query} a [precio]\"* para agregarlo.",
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
        # 3. Crear / Añadir producto al inventario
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
                await message.answer(
                    "Para crear un producto necesito el nombre.\n"
                    "Ejemplo: *\"Crear producto Arroz Diana a 2500 con 20 unidades\"*."
                )
                return

            # Si el usuario no especificó el precio, activar el flujo guiado guardando el nombre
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

            # Si ya se proporcionaron los datos necesarios, crear de inmediato en la BD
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
        # 4. Consultar balance / dinero en caja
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
        # 5. Registrar gasto
        # -------------------------------------------------------------
        elif action == "register_expense":
            concept = (params.get("concept") or "").strip()
            amount = int(params.get("amount") or 0)
            category = (params.get("category") or "Otros").strip()
            payment_method = (params.get("payment_method") or "efectivo").lower()

            if not concept or amount <= 0:
                await message.answer(
                    "Para registrar un gasto necesito el concepto y el valor.\n"
                    "Ejemplo: *\"Registrar gasto de 12000 en bolsas plásticas\"*."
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
        # 6. Consultar fiados / deudas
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

            # Resumen general de fiados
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
        # 7. Registrar abono a deuda
        # -------------------------------------------------------------
        elif action == "register_payment":
            customer_name = (params.get("customer_name") or "").strip()
            amount = int(params.get("amount") or 0)
            payment_method = (params.get("payment_method") or "efectivo").lower()

            if not customer_name or amount <= 0:
                await message.answer(
                    "Para registrar un abono necesito el nombre del cliente y el monto.\n"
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
        # 8. Ayuda
        # -------------------------------------------------------------
        elif action == "help":
            await message.answer(
                "🤖 **Asistente de BarrioMarket**\n\n"
                "Puedo realizar todas las operaciones de tu tienda mediante lenguaje natural:\n\n"
                "📦 **Crear e Inventario:**\n"
                "• *\"Crear producto Arroz Diana a 2500 con 20 unidades\"*\n"
                "• *\"Añadir leche a 3500\"*\n"
                "• *\"Consultar inventario\"* o *\"Buscar aceite\"*\n\n"
                "🛒 **Ventas:**\n"
                "• *\"Vender 2 paquetes de café en efectivo\"*\n"
                "• *\"Fiar 3 gaseosas a Doña Maria\"*\n\n"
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
                "🤖 Disculpa, no comprendí la acción o se encuentra fuera de mi función como asistente de tu tienda.\n\n"
                "Prueba con órdenes cotidianas como:\n"
                "• *\"Crear producto Leche a 3500 con 10 unidades\"*\n"
                "• *\"Vender 3 arroces en efectivo\"*\n"
                "• *\"Consultar inventario\"*\n"
                "• *\"Cuánto dinero se ha vendido hoy\"*\n"
                "• *\"Registrar gasto de 10000 en transporte\"*\n\n"
                "O escribe **/menu** para navegar por botones.",
                parse_mode="Markdown",
            )

    except sales_service.InsufficientStockSaleError as e:
        await message.answer(f"⚠️ **Stock insuficiente:** {e}", parse_mode="Markdown")
    except credit_service.PaymentExceedsBalanceError as e:
        await message.answer(f"⚠️ **Error en abono:** {e}", parse_mode="Markdown")
    except Exception as exc:
        logger.error("Error al procesar acción NLP: %s", exc, exc_info=True)
        await message.answer(f"⚠️ Ocurrió un error al procesar la solicitud: {exc}")
