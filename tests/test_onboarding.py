import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.models.store import Store
from app.models.user import User
from app.services.store_service import (
    get_user_by_telegram_id,
    register_store_and_owner,
)


@pytest.mark.asyncio
async def test_register_store_and_owner_success(db_session: AsyncSession):
    telegram_id = 987654321
    store_name = "Tienda La Esperanza"

    store, user = await register_store_and_owner(
        session=db_session,
        telegram_id=telegram_id,
        store_name=store_name,
    )

    assert store.id is not None
    assert store.name == "Tienda La Esperanza"
    assert user.id is not None
    assert user.telegram_id == telegram_id
    assert user.store_id == store.id

    # Verificar que el modelo User NO tiene campo role en MVP
    assert not hasattr(User, "role")

    # Verificar que se registró en la pista de auditoría
    audit_stmt = select(AuditLog).where(AuditLog.store_id == store.id)
    audit_res = await db_session.execute(audit_stmt)
    audit_entry = audit_res.scalar_one_or_none()
    assert audit_entry is not None
    assert audit_entry.operation == "STORE_CREATED"
    assert audit_entry.user_id == user.id


@pytest.mark.asyncio
async def test_single_store_per_telegram_account_rule(db_session: AsyncSession):
    """
    Regla estricta: Cada cuenta de Telegram tiene UNA sola tienda.
    Si repite el onboarding, se retorna la tienda existente y NO se crea una segunda.
    """
    telegram_id = 1122334455

    # 1. Primer registro
    store_1, user_1 = await register_store_and_owner(
        session=db_session,
        telegram_id=telegram_id,
        store_name="Granero El Paisa",
    )

    # 2. Intento de registrar otra tienda con la misma cuenta de Telegram
    store_2, user_2 = await register_store_and_owner(
        session=db_session,
        telegram_id=telegram_id,
        store_name="Supermercado San Juan",
    )

    # Debe retornar la misma tienda y usuario ya existentes
    assert store_1.id == store_2.id
    assert store_2.name == "Granero El Paisa"
    assert user_1.id == user_2.id

    # Verificar en BD que solo existe una tienda y un usuario
    stores_count = await db_session.execute(select(Store))
    assert len(stores_count.scalars().all()) == 1

    users_count = await db_session.execute(select(User))
    assert len(users_count.scalars().all()) == 1


@pytest.mark.asyncio
async def test_get_user_by_telegram_id_not_found(db_session: AsyncSession):
    user = await get_user_by_telegram_id(db_session, 999999999)
    assert user is None
