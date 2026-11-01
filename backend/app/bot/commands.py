import logging
from aiogram import Bot
from aiogram.types import BotCommand, MenuButtonCommands, MenuButtonWebApp, WebAppInfo

from app.config import get_settings
from app.utils.urls import is_valid_public_https_url

logger = logging.getLogger(__name__)


async def configure_bot_ui(bot: Bot) -> None:
    """Configura los comandos visibles y el botón de menú del bot en Telegram."""
    settings = get_settings()

    # 1. Registrar comandos oficiales en el menú desplegable de Telegram
    commands = [
        BotCommand(command="start", description="Iniciar o ver mi tienda"),
        BotCommand(command="menu", description="Menú principal de opciones"),
        BotCommand(command="venta", description="Registrar una nueva venta"),
        BotCommand(command="inventario", description="Gestionar productos y stock"),
        BotCommand(command="ventas", description="Ver ventas y resumen de hoy"),
        BotCommand(command="fiados", description="Consultar deudas y registrar abonos"),
        BotCommand(command="clientes", description="Administrar clientes de la tienda"),
        BotCommand(command="gastos", description="Registrar y consultar gastos"),
        BotCommand(command="informes", description="Ver informes de ventas, gastos y balance"),
    ]
    try:
        await bot.set_my_commands(commands)
    except Exception as exc:
        logger.warning("No fue posible registrar los comandos en Telegram: %s", exc)

    # 2. Configurar el Menu Button (junto a la caja de texto)
    # Solo se asigna WebApp si la URL es pública HTTPS válida.
    # En caso contrario, se configura como menú de comandos estándar.
    try:
        if is_valid_public_https_url(settings.MINIAPP_URL):
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="📱 Panel",
                    web_app=WebAppInfo(url=settings.MINIAPP_URL.strip()),
                )
            )
            logger.info("Menu Button configurado con WebApp: %s", settings.MINIAPP_URL)
        else:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
            logger.info("Menu Button configurado con comandos estándar (MINIAPP_URL no configurada o privada).")
    except Exception as exc:
        logger.warning("No fue posible configurar el Menu Button en Telegram: %s", exc)
