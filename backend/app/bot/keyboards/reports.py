"""Teclados inline para los informes de ventas, gastos y resumen financiero."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def get_reports_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Menú principal del módulo de informes."""
    buttons = [
        [
            InlineKeyboardButton(text="📊 Resumen Financiero y Caja", callback_data="rep:type:financial"),
        ],
        [
            InlineKeyboardButton(text="🛒 Informe de Ventas", callback_data="rep:type:sales"),
            InlineKeyboardButton(text="💸 Informe de Gastos", callback_data="rep:type:expenses"),
        ],
        [
            InlineKeyboardButton(text="🔙 Volver al menú principal", callback_data="menu:main"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_report_period_keyboard(report_type: str) -> InlineKeyboardMarkup:
    """Selector de periodo para el tipo de informe seleccionado."""
    buttons = [
        [
            InlineKeyboardButton(text="📅 Hoy", callback_data=f"rep:run:{report_type}:hoy"),
            InlineKeyboardButton(text="📆 Ayer", callback_data=f"rep:run:{report_type}:ayer"),
        ],
        [
            InlineKeyboardButton(text="🗓️ Esta semana", callback_data=f"rep:run:{report_type}:esta_semana"),
            InlineKeyboardButton(text="🗓️ Este mes", callback_data=f"rep:run:{report_type}:este_mes"),
        ],
        [
            InlineKeyboardButton(text="🔙 Volver a informes", callback_data="rep:menu"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_report_result_keyboard(report_type: str) -> InlineKeyboardMarkup:
    """Botones al pie del informe generado."""
    buttons = [
        [
            InlineKeyboardButton(text="🔄 Cambiar periodo", callback_data=f"rep:type:{report_type}"),
            InlineKeyboardButton(text="📊 Otro informe", callback_data="rep:menu"),
        ],
        [
            InlineKeyboardButton(text="🔙 Menú principal", callback_data="menu:main"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
