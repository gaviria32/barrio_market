import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage
from redis.asyncio import Redis

from app.bot.handlers.credit import credit_router
from app.bot.handlers.expenses import expenses_router
from app.bot.handlers.inventory import inventory_router
from app.bot.handlers.menu import menu_router
from app.bot.handlers.nlp import nlp_router
from app.bot.handlers.reports import reports_router
from app.bot.handlers.sales import sales_router
from app.bot.handlers.start import start_router
from app.bot.middlewares.auth_middleware import DatabaseAndAuthMiddleware
from app.config import get_settings

logger = logging.getLogger(__name__)


def create_fsm_storage(redis_url: str) -> BaseStorage:
    """Crea el almacenamiento FSM en Redis con fallback a MemoryStorage si Redis no está activo."""
    try:
        redis_client = Redis.from_url(redis_url)
        return RedisStorage(redis=redis_client)
    except Exception as exc:
        logger.warning(
            "No fue posible conectar a Redis en %s (%s). Usando MemoryStorage para desarrollo.",
            redis_url,
            exc,
        )
        return MemoryStorage()


def setup_bot_and_dispatcher() -> tuple[Bot, Dispatcher]:
    settings = get_settings()

    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    storage = create_fsm_storage(settings.REDIS_URL)
    dp = Dispatcher(storage=storage)

    # Registrar middleware de base de datos y autenticación en mensajes y callbacks
    auth_middleware = DatabaseAndAuthMiddleware()
    dp.message.middleware(auth_middleware)
    dp.callback_query.middleware(auth_middleware)

    # 1. Registrar comandos de inicio y menú
    dp.include_router(start_router)
    dp.include_router(menu_router)

    # 2. Registrar el router de Lenguaje Natural (NLP con Groq) ANTES de los routers de búsqueda
    # para procesar la intención completa del usuario
    dp.include_router(nlp_router)

    # 3. Registrar routers específicos de flujos FSM (ventas, crédito, gastos, reportes, inventario)
    dp.include_router(sales_router)
    dp.include_router(credit_router)
    dp.include_router(expenses_router)
    dp.include_router(reports_router)
    dp.include_router(inventory_router)

    return bot, dp
