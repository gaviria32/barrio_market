import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from aiogram.types import Update
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware

from app.bot.bot_instance import setup_bot_and_dispatcher
from app.config import get_settings
from app.routers.miniapp import miniapp_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
bot, dp = setup_bot_and_dispatcher()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Iniciando aplicación BarrioMarket Backend (%s)...", settings.ENVIRONMENT)
    yield
    logger.info("Cerrando sesión de Bot...")
    await bot.session.close()


app = FastAPI(
    title="BarrioMarket API",
    description="Backend transaccional para asistente de tiendas de barrio colombianas.",
    version="0.1.0",
    lifespan=lifespan,
)

# Configuración de CORS estricto para el origen de la Mini App
origins = [origin for origin in [settings.MINIAPP_URL, "http://localhost:5173", "http://localhost:3000"] if origin]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(miniapp_router)


@app.get("/health", status_code=status.HTTP_200_OK, tags=["Sistema"])
async def health_check() -> dict[str, Any]:
    """Endpoint de salud del backend para balanceadores, Docker y monitoreo."""
    return {
        "status": "ok",
        "service": "barrio_market_backend",
        "version": "0.1.0",
        "environment": settings.ENVIRONMENT,
        "timezone": settings.TIMEZONE,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/telegram/webhook", include_in_schema=False)
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(None),
) -> dict[str, str]:
    """
    Endpoint para recibir actualizaciones vía Webhook en producción.
    Valida estrictamente el encabezado X-Telegram-Bot-Api-Secret-Token.
    """
    if x_telegram_bot_api_secret_token != settings.TELEGRAM_WEBHOOK_SECRET:
        logger.warning("Intento de webhook no autorizado con token inválido.")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token secreto de webhook inválido.",
        )

    update_dict = await request.json()
    update = Update.model_validate(update_dict, context={"bot": bot})
    await dp.feed_webhook_update(bot, update)
    return {"status": "ok"}
