from collections.abc import Awaitable, Callable
from typing import Any
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User as TgUser

from app.database import AsyncSessionLocal
from app.services.store_service import get_user_by_telegram_id


class DatabaseAndAuthMiddleware(BaseMiddleware):
    """
    Middleware que:
    1. Provee una sesión de base de datos asíncrona a cada evento.
    2. Carga el usuario y la tienda asociada si ya se encuentra registrado.
    3. Cierra la sesión de BD de forma segura al finalizar.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        if not tg_user:
            return await handler(event, data)

        async with AsyncSessionLocal() as session:
            data["session"] = session
            # Buscar si el usuario ya existe en base de datos
            db_user = await get_user_by_telegram_id(session, tg_user.id)
            data["current_user"] = db_user
            data["current_store"] = db_user.store if db_user else None

            try:
                return await handler(event, data)
            except Exception:
                await session.rollback()
                raise
