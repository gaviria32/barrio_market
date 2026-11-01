"""Módulo de autenticación criptográfica HMAC-SHA256 para Telegram Mini Apps (Fase 5)."""

from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
from urllib.parse import parse_qsl, unquote
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import get_db
from app.models.store import Store
from app.models.user import User

logger = logging.getLogger(__name__)

# Tiempo máximo de validez del initData (1 hora según requerimiento)
MAX_AUTH_AGE_SECONDS = 3600


class TMAAuthError(Exception):
    """Excepción cuando falla la validación del initData."""
    pass


def validate_telegram_init_data(init_data_raw: str, bot_token: str) -> dict:
    """
    Valida criptográficamente la cadena 'initData' enviada por Telegram WebApp:
    1. Extrae el parámetro 'hash'.
    2. Construye el data_check_string ordenando alfabéticamente las claves restantes.
    3. Calcula HMAC-SHA256 con clave secreta derivada de 'WebAppData' y BOT_TOKEN.
    4. Compara el hash con comparación en tiempo constante (hmac.compare_digest).
    5. Verifica que auth_date no tenga más de 1 hora de antigüedad ni esté en el futuro.
    6. Retorna el diccionario con los datos del usuario y sesión validados.
    """
    if not init_data_raw or not init_data_raw.strip():
        raise TMAAuthError("El parámetro initData está vacío.")

    # 1. Separar pares clave=valor
    parsed_pairs = parse_qsl(init_data_raw, keep_blank_values=True)
    params = dict(parsed_pairs)

    received_hash = params.get("hash")
    if not received_hash:
        raise TMAAuthError("initData no contiene el parámetro 'hash'.")

    auth_date_raw = params.get("auth_date")
    if not auth_date_raw or not auth_date_raw.isdigit():
        raise TMAAuthError("initData no contiene un 'auth_date' válido.")

    # 2. Validar expiración (máximo 1 hora = 3600 segundos)
    auth_timestamp = int(auth_date_raw)
    now_timestamp = int(datetime.now(timezone.utc).timestamp())
    age = now_timestamp - auth_timestamp

    if age > MAX_AUTH_AGE_SECONDS:
        raise TMAAuthError(f"La sesión de Telegram ha expirado (antigüedad: {age}s, máximo: {MAX_AUTH_AGE_SECONDS}s).")
    if age < -120:  # Margen de 2 minutos por desfase horario
        raise TMAAuthError("El auth_date de la sesión se encuentra en el futuro.")

    # 3. Construir data_check_string ordenado alfabéticamente excluyendo 'hash'
    check_pairs = [f"{k}={v}" for k, v in sorted(params.items()) if k != "hash"]
    data_check_string = "\n".join(check_pairs)

    # 4. Derivar clave secreta: HMAC_SHA256(key="WebAppData", msg=bot_token)
    secret_key = hmac.new(
        key=b"WebAppData",
        msg=bot_token.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()

    # 5. Calcular hash: HMAC_SHA256(key=secret_key, msg=data_check_string)
    calculated_hash = hmac.new(
        key=secret_key,
        msg=data_check_string.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()

    # 6. Comparación segura en tiempo constante
    if not hmac.compare_digest(calculated_hash, received_hash):
        raise TMAAuthError("La firma criptográfica del initData no coincide (datos alterados o token erróneo).")

    # 7. Decodificar el objeto de usuario si está presente
    user_data = {}
    if "user" in params:
        try:
            user_data = json.loads(params["user"])
        except Exception as exc:
            raise TMAAuthError(f"El campo 'user' en initData no es un JSON válido: {exc}")

    return {
        "user": user_data,
        "auth_date": auth_timestamp,
        "query_id": params.get("query_id"),
        "raw_params": params,
    }


async def get_current_tma_store_and_user(
    authorization: str | None = Header(None, alias="Authorization"),
    session: AsyncSession = Depends(get_db),
) -> tuple[Store, User, dict]:
    """
    Dependencia de FastAPI para proteger todos los endpoints de la Mini App:
    - Extrae el encabezado 'Authorization: tma <initData>'.
    - Valida la firma HMAC-SHA256 y vigencia de la sesión.
    - Obtiene el usuario y la tienda asociada en la base de datos por telegram_id.
    - Si falla la autenticación, responde HTTP 401 Unauthorized.
    """
    settings = get_settings()

    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta el encabezado de autorización 'Authorization: tma <initData>'.",
        )

    # Formato esperado: "tma <initData>"
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "tma":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Formato de autorización no válido. Se espera 'Authorization: tma <initData>'.",
        )

    init_data_raw = parts[1].strip()

    # Soporte aislado de desarrollo local SOLO si ENVIRONMENT == "development"
    if settings.ENVIRONMENT == "development" and init_data_raw.startswith("mock:"):
        # Formato: "mock:tg_id=12345"
        mock_payload = dict(parse_qsl(init_data_raw[5:]))
        telegram_id = int(mock_payload.get("tg_id", 0))
        user_name = mock_payload.get("name", "Tendero Dev")
        validated_user = {"id": telegram_id, "first_name": user_name}
    else:
        try:
            auth_info = validate_telegram_init_data(init_data_raw, settings.BOT_TOKEN)
            validated_user = auth_info["user"]
        except TMAAuthError as exc:
            logger.warning("Fallo de autenticación TMA: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Sesión no válida o expirada: {exc}",
            )

    telegram_id = validated_user.get("id")
    if not telegram_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No se encontró el identificador del usuario de Telegram en la sesión.",
        )

    # Buscar usuario y tienda en la base de datos
    stmt = (
        select(User)
        .where(User.telegram_id == telegram_id)
        .options(selectinload(User.store))
    )
    user = (await session.execute(stmt)).scalar_one_or_none()

    if not user or not user.store:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o tienda no encontrada en BarrioMarket. Inicie primero con /start en el bot de Telegram.",
        )

    if not user.store.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La tienda asociada a esta cuenta se encuentra inactiva.",
        )

    return user.store, user, validated_user
