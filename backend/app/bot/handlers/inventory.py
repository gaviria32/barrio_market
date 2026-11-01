import logging
import uuid
from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.inventory import (
    get_categories_keyboard,
    get_common_presentations_keyboard,
    get_confirmation_keyboard,
    get_edit_fields_keyboard,
    get_inventory_menu_keyboard,
    get_movement_types_keyboard,
    get_product_detail_keyboard,
    get_product_list_keyboard,
)
from app.bot.keyboards.menu import get_main_menu_keyboard
from app.bot.states.inventory import (
    InventoryMovementState,
    ProductCreateState,
    ProductEditState,
    ProductSearchState,
)
from app.models.product import Product
from app.models.store import Store
from app.models.user import User
from app.services.product_service import (
    DuplicateProductError,
    IdempotencyViolationError,
    NegativeStockError,
    ProductNotFoundError,
    create_product,
    deactivate_product,
    get_low_stock_products,
    get_product_by_id,
    register_inventory_movement,
    search_products,
    update_product,
)
from app.utils.currency import format_cop, parse_cop_amount
from app.utils.text import extract_product_search_term

logger = logging.getLogger(__name__)

inventory_router = Router(name="inventory")


# =====================================================================
# 1. Menú Principal de Inventario y Navegación
# =====================================================================

@inventory_router.callback_query(F.data == "menu:inv")
@inventory_router.callback_query(F.data == "inv:menu")
@inventory_router.message(Command("inventario"))
async def handle_inventory_menu(
    event: Message | CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Muestra el menú de inventario con resumen de alertas."""
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    if not current_user or not current_store or not message:
        return

    await state.clear()

    # Contar productos activos y alertas de stock bajo
    all_prods = await search_products(session, current_store.id, limit=200)
    low_stock_prods = [p for p in all_prods if p.current_stock <= p.min_stock]

    text = (
        f"📦 **Gestión de Inventario - {current_store.name}**\n\n"
        f"• Total productos activos: **{len(all_prods)}**\n"
        f"• Alertas de stock bajo / agotados: **{len(low_stock_prods)}**\n\n"
        "Seleccione qué desea hacer:"
    )

    await message.answer(
        text,
        reply_markup=get_inventory_menu_keyboard(),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(F.data == "menu:back")
async def handle_back_to_main_menu(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Regresa al menú principal."""
    await callback.answer()
    await state.clear()
    if callback.message and current_store:
        await callback.message.answer(
            f"📋 **Menú Principal - {current_store.name}**\n\n¿Qué desea gestionar hoy?",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="Markdown",
        )


@inventory_router.callback_query(F.data == "inv:cancel")
async def handle_cancel_flow(
    callback: CallbackQuery,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Cancela el flujo actual y regresa al menú de inventario."""
    await callback.answer("Operación cancelada")
    await state.clear()
    if callback.message and current_store:
        await callback.message.answer(
            "Operación cancelada. ¿Qué desea hacer ahora?",
            reply_markup=get_inventory_menu_keyboard(),
        )


# =====================================================================
# 2. Consultas y Búsqueda de Productos
# =====================================================================

@inventory_router.callback_query(F.data == "inv:search")
async def handle_search_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    """Solicita término de búsqueda."""
    await callback.answer()
    await state.set_state(ProductSearchState.waiting_query)
    if callback.message:
        await callback.message.answer(
            "🔍 Escriba el nombre o palabra clave del producto que busca\n"
            "(ejemplo: *arroz*, *leche* o *¿cuánto aceite me queda?*):",
            parse_mode="Markdown",
        )


@inventory_router.callback_query(F.data.startswith("inv:low"))
async def handle_low_stock_list(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra lista paginada de productos con stock bajo o agotados."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0

    low_products = await get_low_stock_products(session, current_store.id, limit=100)
    if not low_products:
        await callback.message.answer(
            "🎉 **¡Todo en orden!**\n\nNo tiene productos agotados ni con stock bajo en este momento.",
            reply_markup=get_inventory_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    text = f"⚠️ **Productos con Stock Bajo o Agotados ({len(low_products)})**\n\nSeleccione uno para ver detalles o reabastecer:"
    await callback.message.answer(
        text,
        reply_markup=get_product_list_keyboard(low_products, page=page, prefix="inv:low"),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(F.data.startswith("inv:all"))
async def handle_all_products_list(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Muestra la lista de todos los productos activos paginada."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0

    products = await search_products(session, current_store.id, limit=200)
    if not products:
        await callback.message.answer(
            "Aún no tiene productos registrados en su inventario. Presione **➕ Crear producto** para agregar el primero.",
            reply_markup=get_inventory_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    text = f"📋 **Catálogo de Productos ({len(products)})**\n\nSeleccione un producto para ver su detalle:"
    await callback.message.answer(
        text,
        reply_markup=get_product_list_keyboard(products, page=page, prefix="inv:all"),
        parse_mode="Markdown",
    )


@inventory_router.message(ProductSearchState.waiting_query)
async def handle_search_query_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Procesa la búsqueda ingresada por el usuario."""
    if not current_store or not message.text:
        return

    await state.clear()
    search_term = extract_product_search_term(message.text)
    if not search_term:
        search_term = message.text.strip()

    products = await search_products(session, current_store.id, query_text=search_term)

    if not products:
        await message.answer(
            f"No encontré productos activos con el término **'{search_term}'**.\n\n"
            "Verifique la escritura o presione **➕ Crear producto** para agregarlo al inventario.",
            reply_markup=get_inventory_menu_keyboard(),
            parse_mode="Markdown",
        )
        return

    # Si hay una única coincidencia exacta, mostrar detalle directamente
    if len(products) == 1:
        prod = products[0]
        await send_product_detail(message, prod)
        return

    # Si hay múltiples coincidencias, mostrar teclado paginado con botones
    await message.answer(
        f"Encontré {len(products)} productos para **'{search_term}'**:\nSeleccione el que desea consultar:",
        reply_markup=get_product_list_keyboard(products, page=0, prefix="inv:search_p"),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(F.data.startswith("inv:search_p"))
async def handle_search_pagination(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Paginación para resultados de búsqueda."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    # Obtenemos productos generales para paginar
    products = await search_products(session, current_store.id, limit=200)
    await callback.message.edit_reply_markup(
        reply_markup=get_product_list_keyboard(products, page=page, prefix="inv:search_p")
    )


# =====================================================================
# 3. Detalle de Producto
# =====================================================================

async def send_product_detail(target: Message, product: Product) -> None:
    """Renderiza el formato visual del detalle de un producto."""
    text = (
        f"📦 **{product.name}**\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"• **Presentación:** {product.presentation}\n"
        f"• **Categoría:** {product.category}\n"
        f"• **Estado:** {product.status_label}\n"
        f"• **Existencias actuales:** `{product.current_stock}` unidades\n"
        f"• **Precio de venta:** `{format_cop(product.price)}`\n"
        f"• **Precio de costo (compra):** `{format_cop(product.cost)}`\n"
        f"• **Stock mínimo de alerta:** `{product.min_stock}` unidades\n"
    )
    await target.answer(
        text,
        reply_markup=get_product_detail_keyboard(product.id),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(F.data.startswith("p:v:"))
async def handle_view_product_detail(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Abre el detalle de un producto seleccionado."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    product_id = int(callback.data.split(":")[2])
    product = await get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer(
            "El producto no existe o fue desactivado.",
            reply_markup=get_inventory_menu_keyboard(),
        )
        return

    await send_product_detail(callback.message, product)


# =====================================================================
# 4. Creación de Producto (Flujo FSM Guiado)
# =====================================================================

@inventory_router.callback_query(F.data == "inv:create")
async def handle_create_product_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Paso 1: Solicitar nombre del producto."""
    await callback.answer()
    await state.clear()
    await state.set_state(ProductCreateState.waiting_name)
    if callback.message:
        await callback.message.answer(
            "➕ **Crear Nuevo Producto**\n\n"
            "1️⃣ ¿Cuál es el **nombre** del producto?\n"
            "(ejemplo: *Arroz Diana*, *Aceite Premier*, *Leche Entera*):",
            parse_mode="Markdown",
        )


@inventory_router.message(ProductCreateState.waiting_name, F.text)
async def handle_create_name_input(message: Message, state: FSMContext) -> None:
    """Paso 2: Guardar nombre y solicitar categoría."""
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("El nombre debe tener al menos 2 letras. Por favor ingréselo de nuevo:")
        return

    await state.update_data(name=name)
    await state.set_state(ProductCreateState.waiting_category)
    await message.answer(
        f"Nombre: **{name}**\n\n"
        "2️⃣ Seleccione la **categoría** o escriba una personalizada:",
        reply_markup=get_categories_keyboard(),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(ProductCreateState.waiting_category, F.data.startswith("cat:"))
async def handle_create_category_button(callback: CallbackQuery, state: FSMContext) -> None:
    """Procesa categoría seleccionada mediante botón."""
    await callback.answer()
    category = callback.data.split(":")[1]
    await proceed_to_presentation(callback.message, state, category)


@inventory_router.message(ProductCreateState.waiting_category, F.text)
async def handle_create_category_text(message: Message, state: FSMContext) -> None:
    """Procesa categoría escrita libremente por el usuario."""
    category = message.text.strip()
    await proceed_to_presentation(message, state, category)


async def proceed_to_presentation(target: Message, state: FSMContext, category: str) -> None:
    """Paso 3: Guardar categoría y solicitar presentación."""
    await state.update_data(category=category)
    await state.set_state(ProductCreateState.waiting_presentation)
    await target.answer(
        f"Categoría: **{category}**\n\n"
        "3️⃣ Seleccione la **presentación** o escríbala\n"
        "(ejemplo: *1 kg*, *500 ml*, *Unidad*, *Paquete x 6*):",
        reply_markup=get_common_presentations_keyboard(),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(ProductCreateState.waiting_presentation, F.data.startswith("pres:"))
async def handle_create_presentation_button(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    presentation = callback.data.split(":")[1]
    await proceed_to_cost(callback.message, state, presentation)


@inventory_router.message(ProductCreateState.waiting_presentation, F.text)
async def handle_create_presentation_text(message: Message, state: FSMContext) -> None:
    presentation = message.text.strip()
    await proceed_to_cost(message, state, presentation)


async def proceed_to_cost(target: Message, state: FSMContext, presentation: str) -> None:
    """Paso 4: Guardar presentación y solicitar costo."""
    await state.update_data(presentation=presentation)
    await state.set_state(ProductCreateState.waiting_cost)
    await target.answer(
        f"Presentación: **{presentation}**\n\n"
        "4️⃣ ¿Cuánto le costó a usted? (Precio de compra en pesos COP, ej. *3500* o *$3.500*):",
        parse_mode="Markdown",
    )


@inventory_router.message(ProductCreateState.waiting_cost, F.text)
async def handle_create_cost_input(message: Message, state: FSMContext) -> None:
    """Paso 5: Validar costo y solicitar precio de venta."""
    val = parse_cop_amount(message.text)
    if val is None:
        await message.answer(
            "Por favor ingrese un valor válido en pesos COP sin decimales (ejemplo: *3500* o *$3.500*):",
            parse_mode="Markdown",
        )
        return

    await state.update_data(cost=val)
    await state.set_state(ProductCreateState.waiting_price)
    await message.answer(
        f"Costo: **{format_cop(val)}**\n\n"
        "5️⃣ ¿A cómo lo va a vender al público? (Precio de venta en COP, ej. *4500* o *$4.500*):",
        parse_mode="Markdown",
    )


@inventory_router.message(ProductCreateState.waiting_price, F.text)
async def handle_create_price_input(message: Message, state: FSMContext) -> None:
    """Paso 6: Validar precio y solicitar inventario inicial."""
    val = parse_cop_amount(message.text)
    if val is None:
        await message.answer(
            "Por favor ingrese un precio válido en pesos COP sin decimales (ejemplo: *4500* o *$4.500*):",
            parse_mode="Markdown",
        )
        return

    await state.update_data(price=val)
    await state.set_state(ProductCreateState.waiting_initial_stock)
    await message.answer(
        f"Precio de venta: **{format_cop(val)}**\n\n"
        "6️⃣ ¿Cuántas unidades tiene disponibles ahora mismo para inventario inicial? (ejemplo: *20*):",
        parse_mode="Markdown",
    )


@inventory_router.message(ProductCreateState.waiting_initial_stock, F.text)
async def handle_create_initial_stock_input(message: Message, state: FSMContext) -> None:
    """Paso 7: Validar stock inicial y solicitar stock mínimo."""
    text = message.text.strip().replace(" ", "")
    if not text.isdigit() or int(text) < 0:
        await message.answer("Por favor ingrese un número entero positivo para la cantidad inicial (ejemplo: *15*):")
        return

    stock = int(text)
    await state.update_data(initial_stock=stock)
    await state.set_state(ProductCreateState.waiting_min_stock)
    await message.answer(
        f"Cantidad inicial: **{stock}** unidades\n\n"
        "7️⃣ ¿Cuál es el stock mínimo para avisarle cuando se esté agotando? (ejemplo: *5*):",
        parse_mode="Markdown",
    )


@inventory_router.message(ProductCreateState.waiting_min_stock, F.text)
async def handle_create_min_stock_input(message: Message, state: FSMContext) -> None:
    """Paso 8: Pantalla de revisión antes de guardar."""
    text = message.text.strip().replace(" ", "")
    if not text.isdigit() or int(text) < 0:
        await message.answer("Por favor ingrese un número entero para el stock mínimo (ejemplo: *5*):")
        return

    min_stock = int(text)
    data = await state.get_data()
    data["min_stock"] = min_stock

    # Generar token de confirmación para idempotencia
    action_token = uuid.uuid4().hex[:12]
    await state.update_data(min_stock=min_stock, action_token=action_token)
    await state.set_state(ProductCreateState.waiting_confirmation)

    review_text = (
        "📋 **Revise los datos del nuevo producto:**\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Nombre:** {data['name']}\n"
        f"• **Categoría:** {data['category']}\n"
        f"• **Presentación:** {data['presentation']}\n"
        f"• **Precio de compra:** {format_cop(data['cost'])}\n"
        f"• **Precio de venta:** {format_cop(data['price'])}\n"
        f"• **Inventario inicial:** {data['initial_stock']} unidades\n"
        f"• **Stock mínimo alerta:** {min_stock} unidades\n\n"
        "¿Desea guardar este producto en su inventario?"
    )

    await message.answer(
        review_text,
        reply_markup=get_confirmation_keyboard(
            confirm_data=f"c:p:ok:{action_token}",
            cancel_data="inv:cancel",
        ),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(ProductCreateState.waiting_confirmation, F.data.startswith("c:p:ok:"))
async def handle_create_product_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Guarda el producto y registra el movimiento de entrada inicial en la misma transacción."""
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    data = await state.get_data()
    token_in_callback = callback.data.split(":")[3]
    if data.get("action_token") != token_in_callback:
        # Prevención de pulsaciones viejas o reintentos
        await callback.message.answer(
            "Esta confirmación ya expiró o fue procesada.",
            reply_markup=get_inventory_menu_keyboard(),
        )
        await state.clear()
        return

    idempotency_key = f"create_prod:{current_store.id}:{token_in_callback}"

    try:
        product, movement = await create_product(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            name=data["name"],
            category=data["category"],
            presentation=data["presentation"],
            cost=data["cost"],
            price=data["price"],
            initial_stock=data["initial_stock"],
            min_stock=data["min_stock"],
            idempotency_key=idempotency_key,
        )
    except DuplicateProductError as dup_err:
        await callback.message.answer(f"⚠️ {str(dup_err)}", reply_markup=get_inventory_menu_keyboard())
        await state.clear()
        return
    except IdempotencyViolationError:
        await callback.message.answer("Esta operación ya había sido procesada.", reply_markup=get_inventory_menu_keyboard())
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al crear producto: %s", exc, exc_info=True)
        await callback.message.answer(
            "Ocurrió un error al guardar el producto. Por favor intente de nuevo más tarde.",
            reply_markup=get_inventory_menu_keyboard(),
        )
        await state.clear()
        return

    await state.clear()
    await callback.message.answer(
        f"✅ ¡Producto **{product.name} ({product.presentation})** guardado con éxito! 🎉",
        parse_mode="Markdown",
    )
    await send_product_detail(callback.message, product)


# =====================================================================
# 5. Edición de Producto (Sin modificar stock directamente)
# =====================================================================

@inventory_router.callback_query(F.data.startswith("p:ed:"))
async def handle_edit_product_start(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Muestra menú de campos a editar."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    product_id = int(callback.data.split(":")[2])
    product = await get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("Producto no encontrado o inactivo.")
        return

    await state.clear()
    await state.update_data(edit_product_id=product.id)
    await state.set_state(ProductEditState.waiting_field_choice)

    await callback.message.answer(
        f"✏️ **Editar Producto: {product.name} ({product.presentation})**\n\n"
        "Seleccione qué campo desea modificar:\n"
        "*(Nota: El stock no se edita aquí, se modifica mediante movimientos de inventario)*",
        reply_markup=get_edit_fields_keyboard(product.id),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(ProductEditState.waiting_field_choice, F.data.startswith("e:f:"))
async def handle_edit_field_chosen(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Solicita el nuevo valor para el campo elegido."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    parts = callback.data.split(":")
    field = parts[2]
    product_id = int(parts[3])

    product = await get_product_by_id(session, current_store.id, product_id)
    if not product:
        await callback.message.answer("Producto no encontrado.")
        return

    await state.update_data(edit_product_id=product.id, edit_field=field)
    await state.set_state(ProductEditState.waiting_new_value)

    field_labels = {
        "name": ("Nombre", f"Actual: *{product.name}*\nEscriba el nuevo nombre:"),
        "category": ("Categoría", f"Actual: *{product.category}*\nEscriba la nueva categoría o elíjala:"),
        "presentation": ("Presentación", f"Actual: *{product.presentation}*\nEscriba la nueva presentación (ej. 1 kg):"),
        "price": ("Precio de venta", f"Actual: *{format_cop(product.price)}*\nEscriba el nuevo precio de venta en COP:"),
        "cost": ("Precio de compra", f"Actual: *{format_cop(product.cost)}*\nEscriba el nuevo precio de compra en COP:"),
        "min_stock": ("Stock mínimo", f"Actual: *{product.min_stock}*\nEscriba el nuevo stock mínimo de alerta:"),
    }

    _, prompt = field_labels.get(field, (field, "Ingrese el nuevo valor:"))
    await callback.message.answer(prompt, parse_mode="Markdown")


@inventory_router.message(ProductEditState.waiting_new_value, F.text)
async def handle_edit_new_value_input(message: Message, state: FSMContext) -> None:
    """Valida el nuevo valor y muestra pantalla de confirmación."""
    data = await state.get_data()
    field = data.get("edit_field")
    raw = message.text.strip()

    parsed_value = None
    if field in ("price", "cost"):
        parsed_value = parse_cop_amount(raw)
        if parsed_value is None:
            await message.answer("Ingrese un valor en pesos válido sin decimales (ej. 4500 o $4.500):")
            return
    elif field == "min_stock":
        cleaned = raw.replace(" ", "")
        if not cleaned.isdigit() or int(cleaned) < 0:
            await message.answer("Ingrese un número entero para el stock mínimo (ej. 5):")
            return
        parsed_value = int(cleaned)
    else:
        if len(raw) < 1:
            await message.answer("Por favor ingrese un texto válido:")
            return
        parsed_value = raw

    action_token = uuid.uuid4().hex[:12]
    await state.update_data(new_value=parsed_value, action_token=action_token)
    await state.set_state(ProductEditState.waiting_confirmation)

    display_val = format_cop(parsed_value) if field in ("price", "cost") else str(parsed_value)
    await message.answer(
        f"📋 **Confirmar Edición:**\n\n"
        f"• Campo a modificar: **{field}**\n"
        f"• Nuevo valor: **{display_val}**\n\n"
        "¿Desea aplicar este cambio?",
        reply_markup=get_confirmation_keyboard(
            confirm_data=f"c:ed:ok:{action_token}",
            cancel_data=f"p:v:{data['edit_product_id']}",
        ),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(ProductEditState.waiting_confirmation, F.data.startswith("c:ed:ok:"))
async def handle_edit_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Aplica la modificación al producto."""
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    data = await state.get_data()
    token = callback.data.split(":")[3]
    if data.get("action_token") != token:
        await callback.message.answer("Esta confirmación expiró.", reply_markup=get_inventory_menu_keyboard())
        await state.clear()
        return

    field = data["edit_field"]
    val = data["new_value"]
    product_id = data["edit_product_id"]
    idemp_key = f"edit_prod:{current_store.id}:{token}"

    kwargs = {field: val, "idempotency_key": idemp_key}
    try:
        updated = await update_product(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            product_id=product_id,
            **kwargs,
        )
    except DuplicateProductError as dup_err:
        await callback.message.answer(f"⚠️ {str(dup_err)}")
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al actualizar producto: %s", exc)
        await callback.message.answer("Ocurrió un error al actualizar el producto.")
        await state.clear()
        return

    await state.clear()
    await callback.message.answer("✅ Producto actualizado con éxito.")
    await send_product_detail(callback.message, updated)


# =====================================================================
# 6. Registro de Movimientos de Inventario (Entrada, Ajuste, Pérdida, Daño)
# =====================================================================

@inventory_router.callback_query(F.data.startswith("p:mov:"))
async def handle_movement_start(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Paso 1: Muestra selección de tipos de movimiento."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    product_id = int(callback.data.split(":")[2])
    product = await get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("Producto no encontrado.")
        return

    await state.clear()
    await state.update_data(mov_product_id=product.id, current_stock=product.current_stock)
    await state.set_state(InventoryMovementState.waiting_type)

    await callback.message.answer(
        f"🔄 **Movimiento de Inventario: {product.name}**\n\n"
        f"Existencias actuales: **{product.current_stock}** unidades\n\n"
        "Seleccione el tipo de movimiento:",
        reply_markup=get_movement_types_keyboard(product.id),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(InventoryMovementState.waiting_type, F.data.startswith("m:t:"))
async def handle_movement_type_chosen(callback: CallbackQuery, state: FSMContext) -> None:
    """Paso 2: Solicita la cantidad de unidades."""
    await callback.answer()
    if not callback.message:
        return

    parts = callback.data.split(":")
    raw_type = parts[2]
    product_id = int(parts[3])

    await state.update_data(mov_product_id=product_id, mov_type=raw_type)
    await state.set_state(InventoryMovementState.waiting_quantity)

    type_descs = {
        "entrada": "📥 **Entrada** (sumará existencias)",
        "ajuste_add": "➕ **Ajuste positivo** (sumará existencias)",
        "ajuste_sub": "➖ **Ajuste negativo** (restará existencias)",
        "perdida": "📉 **Pérdida** (restará existencias)",
        "dano": "💥 **Daño / Avería** (restará existencias)",
    }

    desc = type_descs.get(raw_type, raw_type)
    await callback.message.answer(
        f"Tipo de movimiento: {desc}\n\n"
        "¿Cuántas unidades desea registrar? (Ingrese un número entero, ej. *10*):",
        parse_mode="Markdown",
    )


@inventory_router.message(InventoryMovementState.waiting_quantity, F.text)
async def handle_movement_quantity_input(message: Message, state: FSMContext) -> None:
    """Paso 3: Valida cantidad y solicita motivo obligatorio."""
    raw = message.text.strip().replace(" ", "")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Por favor ingrese una cantidad entera mayor a cero (ejemplo: *5*):")
        return

    qty = int(raw)
    data = await state.get_data()
    mov_type = data.get("mov_type")
    current_stock = data.get("current_stock", 0)

    # Prevalidación visual de no dejar negativo
    if mov_type in ("ajuste_sub", "perdida", "dano") and (current_stock - qty) < 0:
        await message.answer(
            f"❌ No puede restar {qty} unidades porque solo tiene **{current_stock}** disponibles en inventario.\n\n"
            "Por favor ingrese una cantidad igual o menor al stock actual:",
            parse_mode="Markdown",
        )
        return

    await state.update_data(mov_quantity=qty)
    await state.set_state(InventoryMovementState.waiting_reason)

    await message.answer(
        f"Cantidad: **{qty}** unidades\n\n"
        "Indique el **motivo obligatorio** de este movimiento\n"
        "(ejemplo: *Llegó pedido de distribuidora*, *Conteo físico*, *Producto vencido*):",
        parse_mode="Markdown",
    )


@inventory_router.message(InventoryMovementState.waiting_reason, F.text)
async def handle_movement_reason_input(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Paso 4: Pantalla de confirmación con stock anterior y nuevo."""
    reason = message.text.strip()
    if len(reason) < 3:
        await message.answer("El motivo es obligatorio y debe tener al menos 3 letras. Escríbalo de nuevo:")
        return

    data = await state.get_data()
    product_id = data["mov_product_id"]
    product = await get_product_by_id(session, current_store.id, product_id)
    if not product:
        await message.answer("Producto no encontrado.")
        await state.clear()
        return

    raw_type = data["mov_type"]
    qty = data["mov_quantity"]

    if raw_type in ("entrada", "ajuste_add"):
        new_estimated = product.current_stock + qty
        op_sign = f"+{qty}"
        clean_type = "entrada" if raw_type == "entrada" else "ajuste"
    else:
        new_estimated = product.current_stock - qty
        op_sign = f"-{qty}"
        clean_type = "perdida" if raw_type == "perdida" else ("dano" if raw_type == "dano" else "ajuste")

    action_token = uuid.uuid4().hex[:12]
    await state.update_data(
        clean_type=clean_type,
        signed_quantity=qty if raw_type in ("entrada", "ajuste_add") else -qty,
        reason=reason,
        action_token=action_token,
    )
    await state.set_state(InventoryMovementState.waiting_confirmation)

    review = (
        "📋 **Confirmar Movimiento de Inventario:**\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• **Producto:** {product.name} ({product.presentation})\n"
        f"• **Tipo de movimiento:** {raw_type}\n"
        f"• **Cantidad:** `{op_sign}` unidades\n"
        f"• **Stock actual:** `{product.current_stock}` ➔ **Nuevo estimado:** `{new_estimated}`\n"
        f"• **Motivo:** {reason}\n\n"
        "¿Desea aplicar este movimiento ahora?"
    )

    await message.answer(
        review,
        reply_markup=get_confirmation_keyboard(
            confirm_data=f"c:mov:ok:{action_token}",
            cancel_data=f"p:v:{product.id}",
        ),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(InventoryMovementState.waiting_confirmation, F.data.startswith("c:mov:ok:"))
async def handle_movement_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """Ejecuta el movimiento atómico en la base de datos con bloqueo de fila."""
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    data = await state.get_data()
    token = callback.data.split(":")[3]
    if data.get("action_token") != token:
        await callback.message.answer("Esta confirmación ya no es válida.", reply_markup=get_inventory_menu_keyboard())
        await state.clear()
        return

    product_id = data["mov_product_id"]
    movement_type = data["clean_type"]
    signed_qty = data["signed_quantity"]
    reason = data["reason"]
    idemp_key = f"mov:{current_store.id}:{token}"

    try:
        updated_prod, _ = await register_inventory_movement(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            product_id=product_id,
            movement_type=movement_type,
            quantity=signed_qty,
            reason=reason,
            idempotency_key=idemp_key,
        )
    except NegativeStockError as nse:
        await callback.message.answer(
            f"❌ **Operación rechazada:** {str(nse)}\n\nEl stock no fue modificado.",
            reply_markup=get_inventory_menu_keyboard(),
            parse_mode="Markdown",
        )
        await state.clear()
        return
    except IdempotencyViolationError:
        await callback.message.answer("Este movimiento ya fue registrado previamente.", reply_markup=get_inventory_menu_keyboard())
        await state.clear()
        return
    except Exception as exc:
        logger.error("Error al registrar movimiento: %s", exc)
        await callback.message.answer(
            "Ocurrió un error al registrar el movimiento de stock. Por favor intente de nuevo.",
            reply_markup=get_inventory_menu_keyboard(),
        )
        await state.clear()
        return

    await state.clear()
    await callback.message.answer(
        f"✅ ¡Movimiento registrado con éxito!\n\n"
        f"Nuevo stock de **{updated_prod.name}**: `{updated_prod.current_stock}` unidades.",
        parse_mode="Markdown",
    )
    await send_product_detail(callback.message, updated_prod)


# =====================================================================
# 7. Desactivación de Producto
# =====================================================================

@inventory_router.callback_query(F.data.startswith("p:dea:"))
async def handle_deactivate_start(
    callback: CallbackQuery,
    session: AsyncSession,
    current_store: Store | None,
) -> None:
    """Solicita confirmación antes de desactivar el producto."""
    await callback.answer()
    if not current_store or not callback.message:
        return

    product_id = int(callback.data.split(":")[2])
    product = await get_product_by_id(session, current_store.id, product_id)
    if not product or not product.is_active:
        await callback.message.answer("Producto no encontrado o ya inactivo.")
        return

    text = (
        f"⚠️ **¿Está seguro de desactivar este producto?**\n\n"
        f"• **Producto:** {product.name} ({product.presentation})\n"
        f"• **Existencias actuales:** {product.current_stock} unidades\n\n"
        "*(El producto no se borrará de la base de datos ni afectará ventas pasadas, "
        "pero ya no aparecerá en búsquedas ni alertas)*"
    )

    await callback.message.answer(
        text,
        reply_markup=get_confirmation_keyboard(
            confirm_data=f"c:dea:ok:{product.id}",
            cancel_data=f"p:v:{product.id}",
        ),
        parse_mode="Markdown",
    )


@inventory_router.callback_query(F.data.startswith("c:dea:ok:"))
async def handle_deactivate_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    current_user: User | None,
    current_store: Store | None,
) -> None:
    """Desactiva el producto lógicamente."""
    await callback.answer()
    if not current_user or not current_store or not callback.message:
        return

    product_id = int(callback.data.split(":")[3])
    token = uuid.uuid4().hex[:10]
    idemp_key = f"deact:{current_store.id}:{product_id}:{token}"

    try:
        await deactivate_product(
            session=session,
            store_id=current_store.id,
            user_id=current_user.id,
            product_id=product_id,
            idempotency_key=idemp_key,
        )
    except Exception as exc:
        logger.error("Error al desactivar: %s", exc)
        await callback.message.answer("Error al desactivar el producto.")
        return

    await callback.message.answer(
        "🚫 El producto ha sido desactivado con éxito de su inventario.",
        reply_markup=get_inventory_menu_keyboard(),
    )


# =====================================================================
# 8. Búsqueda en Texto Libre por Mensaje Directo (Idle State)
# =====================================================================

@inventory_router.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def handle_natural_language_inventory_query(
    message: Message,
    session: AsyncSession,
    current_store: Store | None,
    state: FSMContext,
) -> None:
    """
    Atiende preguntas o búsquedas en lenguaje cotidiano recibidas en el chat general
    (ejemplo: 'arroz', '¿cuánto arroz me queda?', 'hay leche?', 'stock de panela').
    """
    if not current_store or not message.text:
        return

    current_state = await state.get_state()
    # Si el usuario ya está en otro flujo conversacional activo, no interceptar
    if current_state is not None:
        return

    raw_text = message.text.strip()
    # Ignorar comandos con barra
    if raw_text.startswith("/"):
        return

    term = extract_product_search_term(raw_text)
    if not term:
        term = raw_text

    # Si es muy corto (menos de 2 letras), no activar búsqueda automática
    if len(term) < 2:
        return

    products = await search_products(session, current_store.id, query_text=term)
    if not products:
        # No molestar si no hay coincidencia, o responder amablemente
        return

    if len(products) == 1:
        await send_product_detail(message, products[0])
    else:
        await message.answer(
            f"🔍 Encontré estos productos para **'{term}'**:",
            reply_markup=get_product_list_keyboard(products, page=0, prefix="inv:search_p"),
            parse_mode="Markdown",
        )
