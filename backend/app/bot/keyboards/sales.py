import math
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from app.models.sale import Sale
from app.utils.currency import format_cop

ITEMS_PER_PAGE = 8


def get_payment_methods_keyboard() -> InlineKeyboardMarkup:
    """Selección de medio de pago: Efectivo, Transferencia y Fiado."""
    buttons = [
        [
            InlineKeyboardButton(text="💵 Efectivo", callback_data="pay:efectivo"),
            InlineKeyboardButton(text="📱 Transferencia", callback_data="pay:transferencia"),
        ],
        [
            InlineKeyboardButton(text="📒 Fiado (a crédito)", callback_data="pay:fiado"),
        ],
        [
            InlineKeyboardButton(text="🛒 Volver al carrito", callback_data="cart:view"),
            InlineKeyboardButton(text="❌ Cancelar venta", callback_data="cart:cancel_sale"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_sale_customer_picker_keyboard(customers: list, page: int = 0, page_size: int = 6) -> InlineKeyboardMarkup:
    """Teclado para seleccionar un cliente registrado al cobrar fiado."""
    total_pages = max(1, math.ceil(len(customers) / page_size))
    current_page = max(0, min(page, total_pages - 1))
    start_idx = current_page * page_size
    page_items = customers[start_idx : start_idx + page_size]

    buttons = []
    for c in page_items:
        doc_str = f" · C.C. {c.document_id}" if getattr(c, "document_id", None) else ""
        label = f"👤 {c.name}{doc_str}"
        if len(label) > 42:
            label = label[:39] + "..."
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"pay:c_sel:{c.id}")])

    # Fila de navegación
    nav_row = []
    if current_page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Ant.", callback_data=f"pay:c_pg:{current_page - 1}"))
    if total_pages > 1:
        nav_row.append(InlineKeyboardButton(text=f"📄 {current_page + 1}/{total_pages}", callback_data="noop"))
    if current_page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Sig. ➡️", callback_data=f"pay:c_pg:{current_page + 1}"))
    if nav_row:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="➕ Registrar nuevo cliente", callback_data="pay:c_new"),
    ])
    buttons.append([
        InlineKeyboardButton(text="🔙 Cambiar medio de pago", callback_data="cart:checkout"),
        InlineKeyboardButton(text="❌ Cancelar venta", callback_data="cart:cancel_sale"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_stock_insufficient_keyboard(product_id: int, available_stock: int) -> InlineKeyboardMarkup:
    """
    Tres opciones requeridas cuando el stock solicitado supera el disponible:
    1. Agregar las disponibles
    2. Ajustar inventario
    3. Cancelar
    """
    buttons = []
    if available_stock > 0:
        buttons.append([
            InlineKeyboardButton(
                text=f"📦 Agregar las {available_stock} disponibles",
                callback_data=f"c:avail:{product_id}:{available_stock}",
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="🔄 Ajustar inventario",
            callback_data=f"c:adj:{product_id}",
        ),
        InlineKeyboardButton(
            text="❌ Cancelar",
            callback_data="cart:cancel_item",
        ),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_cart_keyboard() -> InlineKeyboardMarkup:
    """Opciones principales del carrito de compras."""
    buttons = [
        [
            InlineKeyboardButton(text="➕ Agregar otro producto", callback_data="cart:add_more"),
            InlineKeyboardButton(text="💳 Continuar al pago", callback_data="cart:checkout"),
        ],
        [
            InlineKeyboardButton(text="✏️ Modificar carrito", callback_data="cart:edit"),
            InlineKeyboardButton(text="❌ Cancelar venta", callback_data="cart:cancel_sale"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_cart_edit_keyboard(cart_items: list[dict]) -> InlineKeyboardMarkup:
    """Permite seleccionar un producto del carrito para cambiar cantidad o eliminarlo."""
    buttons = []
    for item in cart_items:
        p_id = item["product_id"]
        name = item["name"]
        pres = item["presentation"]
        qty = item["quantity"]
        short_name = f"{name} ({pres}) x{qty}"
        if len(short_name) > 32:
            short_name = short_name[:29] + "..."

        buttons.append([
            InlineKeyboardButton(text=f"✏️ {short_name}", callback_data=f"ce:qty:{p_id}"),
            InlineKeyboardButton(text="🗑️ Quitar", callback_data=f"ce:del:{p_id}"),
        ])

    buttons.append([
        InlineKeyboardButton(text="🔙 Volver al carrito", callback_data="cart:view"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_sale_review_keyboard(action_token: str) -> InlineKeyboardMarkup:
    """Pantalla de confirmación previa a guardar la venta en base de datos."""
    buttons = [
        [
            InlineKeyboardButton(text="✅ Confirmar venta", callback_data=f"s:ok:{action_token}"),
        ],
        [
            InlineKeyboardButton(text="🛒 Volver a editar", callback_data="cart:view"),
            InlineKeyboardButton(text="❌ Cancelar venta", callback_data="cart:cancel_sale"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_sales_history_keyboard(sales: list[Sale], page: int = 0) -> InlineKeyboardMarkup:
    """Lista paginada de ventas de hoy."""
    total_items = len(sales)
    total_pages = max(1, math.ceil(total_items / ITEMS_PER_PAGE))
    current_page = max(0, min(page, total_pages - 1))

    start_idx = current_page * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    page_sales = sales[start_idx:end_idx]

    buttons = []
    for s in page_sales:
        status_icon = "🟢" if s.status == "confirmada" else "🔴 Anulada"
        text = f"{s.invoice_code} · {s.formatted_time} · {format_cop(s.total)} ({status_icon})"
        if len(text) > 42:
            text = text[:39] + "..."
        buttons.append([
            InlineKeyboardButton(text=text, callback_data=f"s:v:{s.id}")
        ])

    nav_row = []
    if current_page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ Anterior", callback_data=f"s:hist:{current_page - 1}")
        )
    if total_pages > 1:
        nav_row.append(
            InlineKeyboardButton(text=f"Pág. {current_page + 1}/{total_pages}", callback_data="noop")
        )
    if current_page < total_pages - 1:
        nav_row.append(
            InlineKeyboardButton(text="Siguiente ➡️", callback_data=f"s:hist:{current_page + 1}")
        )

    if nav_row:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="🏠 Menú principal", callback_data="menu:back"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_sale_detail_keyboard(sale: Sale) -> InlineKeyboardMarkup:
    """Botones en el detalle de una venta: anular si confirmada, volver al historial."""
    buttons = []
    if sale.status == "confirmada":
        buttons.append([
            InlineKeyboardButton(text="🚫 Anular esta venta", callback_data=f"s:anul:{sale.id}"),
        ])

    buttons.append([
        InlineKeyboardButton(text="📜 Volver al historial", callback_data="s:hist:0"),
        InlineKeyboardButton(text="🏠 Menú principal", callback_data="menu:back"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_cancel_sale_confirm_keyboard(sale_id: int) -> InlineKeyboardMarkup:
    """Confirmación obligatoria para anular una venta."""
    buttons = [
        [
            InlineKeyboardButton(text="⚠️ Sí, anular venta", callback_data=f"s:anul_c:{sale_id}"),
            InlineKeyboardButton(text="❌ No, regresar", callback_data=f"s:v:{sale_id}"),
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
