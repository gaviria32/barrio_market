"""Teclados inline para la gestión de gastos en el Bot de Telegram."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from app.models.expense import Expense
from app.services.expense_service import EXPENSE_CATEGORIES
from app.utils.currency import format_cop


def get_expenses_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Menú principal del módulo de gastos."""
    buttons = [
        [
            InlineKeyboardButton(text="➕ Registrar gasto", callback_data="exp:new"),
            InlineKeyboardButton(text="📋 Ver gastos recientes", callback_data="exp:list:0"),
        ],
        [
            InlineKeyboardButton(text="🔙 Volver al menú principal", callback_data="menu:main"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_expense_categories_keyboard() -> InlineKeyboardMarkup:
    """Teclado con las categorías de gastos predefinidas."""
    category_icons = {
        "Servicios públicos": "💡",
        "Arriendo": "🏠",
        "Transporte": "🛵",
        "Compra de elementos": "📦",
        "Mantenimiento": "🔧",
        "Otros": "📝",
    }

    buttons = []
    row = []
    for cat in EXPENSE_CATEGORIES:
        icon = category_icons.get(cat, "📌")
        btn = InlineKeyboardButton(text=f"{icon} {cat}", callback_data=f"exp:cat:{cat}")
        row.append(btn)
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([InlineKeyboardButton(text="❌ Cancelar", callback_data="exp:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_expense_payment_method_keyboard() -> InlineKeyboardMarkup:
    """Selección de medio de pago para el gasto (efectivo o transferencia)."""
    buttons = [
        [
            InlineKeyboardButton(text="💵 Efectivo", callback_data="exp:pm:efectivo"),
            InlineKeyboardButton(text="📱 Transferencia", callback_data="exp:pm:transferencia"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data="exp:cancel"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_expense_skip_description_keyboard() -> InlineKeyboardMarkup:
    """Botón para omitir el ingreso de la descripción opcional."""
    buttons = [
        [
            InlineKeyboardButton(text="⏩ Omitir", callback_data="exp:skip_desc"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data="exp:cancel"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_expense_review_keyboard(action_token: str) -> InlineKeyboardMarkup:
    """Pantalla de confirmación previa antes de guardar el gasto."""
    buttons = [
        [
            InlineKeyboardButton(text="✅ Confirmar gasto", callback_data=f"exp:ok:{action_token}"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data="exp:cancel"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_expenses_list_keyboard(
    expenses: list[Expense],
    page: int = 0,
    page_size: int = 5,
) -> InlineKeyboardMarkup:
    """Lista paginada de gastos recientes."""
    total_items = len(expenses)
    start_idx = page * page_size
    end_idx = start_idx + page_size
    current_page_items = expenses[start_idx:end_idx]

    buttons = []
    for exp in current_page_items:
        txt = f"{exp.formatted_date} • {exp.concept} ({format_cop(exp.amount)})"
        buttons.append([InlineKeyboardButton(text=txt, callback_data=f"exp:det:{exp.id}")])

    # Controles de paginación
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Anterior", callback_data=f"exp:list:{page-1}"))

    total_pages = (total_items + page_size - 1) // page_size if total_items > 0 else 1
    nav_row.append(InlineKeyboardButton(text=f"Pág {page+1}/{total_pages}", callback_data="noop"))

    if end_idx < total_items:
        nav_row.append(InlineKeyboardButton(text="Siguiente ➡️", callback_data=f"exp:list:{page+1}"))

    if len(nav_row) > 1:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="➕ Registrar gasto", callback_data="exp:new"),
        InlineKeyboardButton(text="🔙 Menú gastos", callback_data="exp:menu"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_expense_detail_keyboard() -> InlineKeyboardMarkup:
    """Teclado para la vista de detalle de un gasto individual."""
    buttons = [
        [
            InlineKeyboardButton(text="📋 Volver a la lista", callback_data="exp:list:0"),
            InlineKeyboardButton(text="🔙 Menú de gastos", callback_data="exp:menu"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
