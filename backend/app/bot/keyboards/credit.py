import math
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.models.customer import Customer
from app.models.receivable import Receivable
from app.utils.currency import format_cop


def get_credit_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Menú principal del módulo de Fiados y Gestión de Deudas."""
    buttons = [
        [
            InlineKeyboardButton(text="📋 Deudas pendientes", callback_data="d:list:0"),
            InlineKeyboardButton(text="💵 Registrar abono", callback_data="d:pay_sel"),
        ],
        [
            InlineKeyboardButton(text="👥 Gestión de clientes", callback_data="c:menu"),
        ],
        [
            InlineKeyboardButton(text="🏠 Menú principal", callback_data="menu:back"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_customer_menu_keyboard() -> InlineKeyboardMarkup:
    """Submenú de gestión de clientes."""
    buttons = [
        [
            InlineKeyboardButton(text="➕ Nuevo cliente", callback_data="c:new"),
            InlineKeyboardButton(text="🔍 Buscar cliente", callback_data="c:search"),
        ],
        [
            InlineKeyboardButton(text="📋 Ver clientes activos", callback_data="c:list:0"),
        ],
        [
            InlineKeyboardButton(text="🔙 Volver a Fiados", callback_data="d:menu"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_customers_list_keyboard(
    customers: list[Customer],
    page: int = 0,
    page_size: int = 6,
    prefix: str = "c:v",
) -> InlineKeyboardMarkup:
    """Lista paginada de clientes."""
    total_pages = max(1, math.ceil(len(customers) / page_size))
    current_page = max(0, min(page, total_pages - 1))
    start_idx = current_page * page_size
    page_items = customers[start_idx : start_idx + page_size]

    buttons = []
    for c in page_items:
        doc_str = f" · C.C. {c.document_id}" if c.document_id else ""
        label = f"👤 {c.name}{doc_str}"
        if len(label) > 42:
            label = label[:39] + "..."
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"{prefix}:{c.id}")])

    # Fila de paginación
    nav_row = []
    if current_page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Ant.", callback_data=f"c:list:{current_page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {current_page + 1}/{total_pages}", callback_data="noop"))
    if current_page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Sig. ➡️", callback_data=f"c:list:{current_page + 1}"))

    if len(nav_row) > 1 or total_pages > 1:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="➕ Nuevo cliente", callback_data="c:new"),
        InlineKeyboardButton(text="🔙 Volver a Fiados", callback_data="d:menu"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_customer_detail_keyboard(customer_id: int, is_active: bool = True) -> InlineKeyboardMarkup:
    """Acciones disponibles sobre el detalle de un cliente."""
    buttons = [
        [
            InlineKeyboardButton(text="📋 Deudas del cliente", callback_data=f"c:debts:{customer_id}"),
            InlineKeyboardButton(text="✏️ Editar datos", callback_data=f"c:edit:{customer_id}"),
        ],
    ]
    if is_active:
        buttons.append([
            InlineKeyboardButton(text="🚫 Desactivar cliente", callback_data=f"c:deact:{customer_id}"),
        ])
    buttons.append([
        InlineKeyboardButton(text="👥 Lista de clientes", callback_data="c:list:0"),
        InlineKeyboardButton(text="🏠 Menú Fiados", callback_data="d:menu"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_pending_debts_keyboard(
    debts: list[Receivable],
    page: int = 0,
    page_size: int = 6,
) -> InlineKeyboardMarkup:
    """Lista paginada de deudas pendientes."""
    total_pages = max(1, math.ceil(len(debts) / page_size))
    current_page = max(0, min(page, total_pages - 1))
    start_idx = current_page * page_size
    page_items = debts[start_idx : start_idx + page_size]

    buttons = []
    for d in page_items:
        cust_name = d.customer.name if d.customer else "Cliente"
        label = f"📌 {cust_name} · Saldo: {format_cop(d.pending_balance)}"
        if len(label) > 42:
            label = label[:39] + "..."
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"d:v:{d.id}")])

    # Fila de navegación
    nav_row = []
    if current_page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Ant.", callback_data=f"d:list:{current_page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {current_page + 1}/{total_pages}", callback_data="noop"))
    if current_page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Sig. ➡️", callback_data=f"d:list:{current_page + 1}"))

    if len(nav_row) > 1 or total_pages > 1:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton(text="🔙 Volver a Fiados", callback_data="d:menu"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_debt_detail_keyboard(receivable_id: int, can_pay: bool = True) -> InlineKeyboardMarkup:
    """Acciones sobre el detalle de una deuda."""
    buttons = []
    if can_pay:
        buttons.append([
            InlineKeyboardButton(text="💵 Registrar abono", callback_data=f"d:pay:{receivable_id}"),
        ])
    buttons.append([
        InlineKeyboardButton(text="📜 Historial de abonos", callback_data=f"d:hist:{receivable_id}"),
    ])
    buttons.append([
        InlineKeyboardButton(text="📋 Ver otras deudas", callback_data="d:list:0"),
        InlineKeyboardButton(text="🏠 Menú Fiados", callback_data="d:menu"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_payment_method_for_abono_keyboard() -> InlineKeyboardMarkup:
    """Selección de medio de pago para registrar un abono."""
    buttons = [
        [
            InlineKeyboardButton(text="💵 Efectivo", callback_data="ab:pm:efectivo"),
            InlineKeyboardButton(text="📱 Transferencia", callback_data="ab:pm:transferencia"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar abono", callback_data="ab:cancel"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_abono_review_keyboard(action_token: str) -> InlineKeyboardMarkup:
    """Confirmación del abono antes de guardar."""
    buttons = [
        [
            InlineKeyboardButton(text="✅ Confirmar abono", callback_data=f"ab:ok:{action_token}"),
        ],
        [
            InlineKeyboardButton(text="❌ Cancelar", callback_data="ab:cancel"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_skip_keyboard(callback_data: str) -> InlineKeyboardMarkup:
    """Botón para omitir un campo opcional."""
    buttons = [
        [InlineKeyboardButton(text="⏩ Omitir", callback_data=callback_data)],
        [InlineKeyboardButton(text="❌ Cancelar", callback_data="c:cancel")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
