from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from app.config import get_settings
from app.utils.urls import is_valid_public_https_url


def get_main_menu_keyboard(miniapp_url: str | None = None) -> InlineKeyboardMarkup:
    """
    Retorna el teclado inline principal con identificadores cortos en callback_data.
    El botón 'Abrir panel visual' solo se agrega si la URL configurada es una URL
    HTTPS pública válida (no vacía, no localhost, no redes privadas).
    """
    target_url = miniapp_url if miniapp_url is not None else get_settings().MINIAPP_URL

    buttons = [
        [
            InlineKeyboardButton(text="🛒 Registrar venta", callback_data="menu:sale"),
            InlineKeyboardButton(text="📦 Consultar inventario", callback_data="menu:inv"),
        ],
        [
            InlineKeyboardButton(text="📒 Fiados", callback_data="menu:credit"),
            InlineKeyboardButton(text="💸 Registrar gasto", callback_data="menu:expense"),
        ],
        [
            InlineKeyboardButton(text="📊 Ver informes", callback_data="menu:report"),
        ],
    ]

    # Solo agregar el botón de la Mini App si la URL cumple los requisitos estrictos de Telegram
    if is_valid_public_https_url(target_url):
        buttons.append([
            InlineKeyboardButton(
                text="📱 Abrir panel visual",
                web_app=WebAppInfo(url=target_url.strip())
            ),
        ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)
