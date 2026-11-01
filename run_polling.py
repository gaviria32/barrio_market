"""Script para ejecutar el bot de Telegram en modo Long Polling durante el desarrollo local."""

import asyncio
import logging
import os
import sys

# Asegurar que la carpeta backend esté en el sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "backend")))

from app.bot.bot_instance import setup_bot_and_dispatcher
from app.bot.commands import configure_bot_ui
from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("BarrioMarketPolling")


async def main() -> None:
    settings = get_settings()
    logger.info("==================================================")
    logger.info("Iniciando BarrioMarket Bot en modo Polling (Desarrollo)")
    logger.info("Entorno: %s", settings.ENVIRONMENT)
    logger.info("Zona horaria: %s", settings.TIMEZONE)
    logger.info("==================================================")

    if settings.BOT_TOKEN.startswith("123456789:ABC"):
        logger.warning(
            "ADVERTENCIA: Está usando un BOT_TOKEN de ejemplo en .env. "
            "Configure su token real de @BotFather para recibir mensajes en Telegram."
        )

    bot, dp = setup_bot_and_dispatcher()

    try:
        # Eliminar cualquier webhook previo antes de iniciar polling
        await bot.delete_webhook(drop_pending_updates=True)
        await configure_bot_ui(bot)
        logger.info("Webhook previo eliminado y UI de Telegram configurada. Escuchando actualizaciones...")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        logger.info("Sesión del bot cerrada correctamente.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot detenido por el usuario.")
