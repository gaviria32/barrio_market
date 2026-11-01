import math
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from app.models.product import Product

ITEMS_PER_PAGE = 8


def get_inventory_menu_keyboard() -> InlineKeyboardMarkup:
    """Menú secundario de inventario."""
    buttons = [
        [
            InlineKeyboardButton(text="🔍 Buscar producto", callback_data="inv:search"),
            InlineKeyboardButton(text="➕ Crear producto", callback_data="inv:create"),
        ],
        [
            InlineKeyboardButton(text="⚠️ Stock bajo / agotados", callback_data="inv:low:0"),
            InlineKeyboardButton(text="📋 Ver todos", callback_data="inv:all:0"),
        ],
        [
            InlineKeyboardButton(text="🔙 Volver al menú principal", callback_data="menu:back"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_categories_keyboard() -> InlineKeyboardMarkup:
    """Catálogo sugerido de categorías con acceso rápido."""
    categories = [
        ["Abarrotes", "Lácteos"],
        ["Bebidas", "Aseo"],
        ["Pasabocas", "Otros"],
    ]
    keyboard = []
    for row in categories:
        keyboard.append([
            InlineKeyboardButton(text=cat, callback_data=f"cat:{cat}")
            for cat in row
        ])
    keyboard.append([InlineKeyboardButton(text="❌ Cancelar", callback_data="inv:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_common_presentations_keyboard() -> InlineKeyboardMarkup:
    """Presentaciones sugeridas comunes en tiendas de barrio."""
    presentations = [
        ["Unidad", "1 kg", "500 g"],
        ["1 L", "500 ml", "Paquete"],
        ["Caja", "Libra", "Bolsa"],
    ]
    keyboard = []
    for row in presentations:
        keyboard.append([
            InlineKeyboardButton(text=p, callback_data=f"pres:{p}")
            for p in row
        ])
    keyboard.append([InlineKeyboardButton(text="❌ Cancelar", callback_data="inv:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_product_list_keyboard(
    products: list[Product],
    page: int = 0,
    prefix: str = "inv:all",
) -> InlineKeyboardMarkup:
    """
    Teclado paginado para listas de productos (máximo 8 productos por página).
    Muestra estado, nombre, presentación y stock disponible.
    """
    total_items = len(products)
    total_pages = max(1, math.ceil(total_items / ITEMS_PER_PAGE))
    current_page = max(0, min(page, total_pages - 1))

    start_idx = current_page * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    page_products = products[start_idx:end_idx]

    buttons = []
    for p in page_products:
        # Etiqueta corta ej. "🟢 Arroz Diana (1 kg) · 15 disp."
        status_icon = "🔴" if p.current_stock == 0 else ("🟡" if p.current_stock <= p.min_stock else "🟢")
        label = f"{status_icon} {p.name} ({p.presentation}) · {p.current_stock}"
        if len(label) > 40:
            label = label[:37] + "..."
        buttons.append([
            InlineKeyboardButton(text=label, callback_data=f"p:v:{p.id}")
        ])

    # Fila de paginación si hay más de 1 página
    nav_row = []
    if current_page > 0:
        nav_row.append(
            InlineKeyboardButton(text="⬅️ Anterior", callback_data=f"{prefix}:{current_page - 1}")
        )
    if total_pages > 1:
        nav_row.append(
            InlineKeyboardButton(text=f"Pág. {current_page + 1}/{total_pages}", callback_data="noop")
        )
    if current_page < total_pages - 1:
        nav_row.append(
            InlineKeyboardButton(text="Siguiente ➡️", callback_data=f"{prefix}:{current_page + 1}")
        )

    if nav_row:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="🔙 Volver a Inventario", callback_data="inv:menu")
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_product_detail_keyboard(product_id: int) -> InlineKeyboardMarkup:
    """Botones de acción disponibles en el detalle del producto."""
    buttons = [
        [
            InlineKeyboardButton(text="🔄 Movimiento de stock", callback_data=f"p:mov:{product_id}"),
            InlineKeyboardButton(text="✏️ Editar", callback_data=f"p:ed:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="🚫 Desactivar producto", callback_data=f"p:dea:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="🔙 Volver a Inventario", callback_data="inv:menu"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_movement_types_keyboard(product_id: int) -> InlineKeyboardMarkup:
    """Selección del tipo de movimiento de inventario."""
    buttons = [
        [
            InlineKeyboardButton(text="📥 Entrada (sumar)", callback_data=f"m:t:entrada:{product_id}"),
            InlineKeyboardButton(text="➕ Ajuste (sumar)", callback_data=f"m:t:ajuste_add:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="➖ Ajuste (restar)", callback_data=f"m:t:ajuste_sub:{product_id}"),
            InlineKeyboardButton(text="📉 Pérdida (restar)", callback_data=f"m:t:perdida:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="💥 Daño (restar)", callback_data=f"m:t:dano:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data=f"p:v:{product_id}"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_edit_fields_keyboard(product_id: int) -> InlineKeyboardMarkup:
    """Selección del campo a editar en el producto."""
    buttons = [
        [
            InlineKeyboardButton(text="Nombre", callback_data=f"e:f:name:{product_id}"),
            InlineKeyboardButton(text="Categoría", callback_data=f"e:f:category:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="Presentación", callback_data=f"e:f:presentation:{product_id}"),
            InlineKeyboardButton(text="Precio venta", callback_data=f"e:f:price:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="Precio compra", callback_data=f"e:f:cost:{product_id}"),
            InlineKeyboardButton(text="Stock mínimo", callback_data=f"e:f:min_stock:{product_id}"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data=f"p:v:{product_id}"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_confirmation_keyboard(confirm_data: str, cancel_data: str) -> InlineKeyboardMarkup:
    """Teclado de revisión y confirmación estricta antes de persistir cambios."""
    buttons = [
        [
            InlineKeyboardButton(text="✅ Confirmar", callback_data=confirm_data),
            InlineKeyboardButton(text="❌ Cancelar", callback_data=cancel_data),
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
